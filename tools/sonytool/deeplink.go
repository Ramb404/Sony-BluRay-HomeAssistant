package main

// deeplink: a guided test of whether the player's DIAL app launcher accepts a payload that opens a specific
// video (a YouTube video id, a Netflix title) instead of only the app's home screen. DIAL is the protocol the
// integration already uses to start apps, and by the standard the POST body is passed to the app. Whether this
// player forwards it is what this test finds out. It needs no pairing. Saves a file to Downloads.
// Run from the shell:  deeplink

import (
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

type deepTry struct {
	label, ctype, body string
}

func cmdDeeplink(_ []string) {
	if !needHost() {
		return
	}
	path := filepath.Join(downloadsDir(), "sony-bluray-deeplink-"+time.Now().Format("20060102-150405")+".txt")
	orig := os.Stdout
	rp, wp, err := os.Pipe()
	if err != nil {
		fmt.Println("cannot capture output:", err)
		return
	}
	var cap capture
	os.Stdout = wp
	done := make(chan struct{})
	go func() { _, _ = io.Copy(io.MultiWriter(orig, &cap), rp); close(done) }()
	save := func() {
		time.Sleep(50 * time.Millisecond)
		cap.mu.Lock()
		txt := cap.buf.String()
		cap.mu.Unlock()
		_ = os.WriteFile(path, []byte(strings.ReplaceAll(mask(strings.ReplaceAll(txt, "\r\n", "\n")), "\n", "\r\n")), 0o644)
	}
	defer func() {
		save()
		_ = wp.Close()
		<-done
		os.Stdout = orig
		fmt.Println("\nSaved to:", path)
		fmt.Println("Please send that file back.")
	}()

	fmt.Println("##### Deep-link test   tool version", toolVersion, "  ", time.Now().Format(time.RFC3339))
	fmt.Println("host:", cfg.Host)
	fmt.Println("This starts apps on the player WITH extra data, to see whether a specific video opens.")
	fmt.Println("Before you start: turn the player on, leave it on the HOME screen, no disc playing, and have the TV on.")
	fmt.Println("Each try restarts the app. Nothing is bought, changed or saved.")
	if !askYN("Ready?", true) {
		return
	}

	client := &http.Client{Timeout: 10 * time.Second}
	base := fmt.Sprintf("http://%s:%d", cfg.Host, portDIAL)
	getApp := func(id string) string {
		r, err := client.Get(base + "/apps/" + id)
		if err != nil {
			return "error: " + err.Error()
		}
		b, _ := io.ReadAll(io.LimitReader(r.Body, 1<<16))
		r.Body.Close()
		return fmt.Sprintf("HTTP %d  %s", r.StatusCode, strings.Join(strings.Fields(string(b)), " "))
	}

	// ---------------------------------------------------------------- Part 1: what the player lists
	fmt.Println("\n=== PART 1: apps the player lists, and what each says about itself")
	r, err := client.Get(base + "/appslist")
	if err != nil {
		fmt.Println("  The player did not answer the app list:", err)
		return
	}
	lb, _ := io.ReadAll(io.LimitReader(r.Body, 1<<18))
	r.Body.Close()
	type app struct{ id, name string }
	var apps []app
	for _, blk := range regexp.MustCompile(`(?s)<app\b.*?</app>`).FindAllString(string(lb), -1) {
		a := app{tagVal(blk, "id"), tagVal(blk, "name")}
		apps = append(apps, a)
		fmt.Printf("  %-44s %s\n", a.id, a.name)
		fmt.Printf("      %s\n", clip(getApp(a.id), 700))
	}
	save()

	find := func(words ...string) *app {
		for i := range apps {
			l := strings.ToLower(apps[i].id + " " + apps[i].name)
			for _, w := range words {
				if strings.Contains(l, w) {
					return &apps[i]
				}
			}
		}
		return nil
	}

	runTries := func(a *app, tries []deepTry) {
		for i, t := range tries {
			fmt.Printf("\n--- %s  try %d of %d: %s\n", a.name, i+1, len(tries), t.label)
			fmt.Println("    On the remote, press HOME so the app closes, wait for the Home screen, then press Enter.")
			pause("Ready?")
			req, _ := http.NewRequest("POST", base+"/apps/"+a.id, strings.NewReader(t.body))
			if t.ctype != "" {
				req.Header.Set("Content-Type", t.ctype)
			}
			fmt.Printf("    POST /apps/%s  Content-Type=%q  body=%q\n", a.id, t.ctype, t.body)
			resp, err := client.Do(req)
			if err != nil {
				fmt.Println("    error:", err)
				continue
			}
			b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<14))
			resp.Body.Close()
			fmt.Printf("    HTTP %d  Location=%q  body=%q\n", resp.StatusCode, resp.Header.Get("Location"), clip(strings.Join(strings.Fields(string(b)), " "), 300))
			time.Sleep(8 * time.Second)
			fmt.Printf("    app state after 8 s: %s\n", clip(getApp(a.id), 400))
			fmt.Println("    Look at the TV. What appeared: the app's home screen, a loading screen, or the specific video/title?")
			fmt.Printf("    You said: %s\n", ask("    > ", "(no answer)"))
			save()
		}
	}

	// ---------------------------------------------------------------- Part 2: YouTube
	if yt := find("youtube", "ytleanback"); yt != nil {
		fmt.Println("\n=== PART 2: YouTube. The video is the 19-second 'Me at the zoo' (id jNQXAC9IVRw).")
		fmt.Println("    A plain video id already worked in an earlier run. It is repeated first as a control.")
		runTries(yt, []deepTry{
			{"control: v=<video id> (worked before)", "text/plain", "v=jNQXAC9IVRw"},
			{"start time: v=<id>&t=10 (the video should start about 10 seconds in)", "text/plain", "v=jNQXAC9IVRw&t=10"},
			{"playlist with a video: v=<id>&list=<playlist id>", "text/plain", "v=jNQXAC9IVRw&list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"},
			{"playlist only: list=<playlist id>", "text/plain", "list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"},
		})
		fmt.Println("    (For the playlist tries, a playlist that opens or a 'playlist unavailable' message both tell me the payload was used.)")

		fmt.Println("\n=== PART 2b: YouTube playlists. Tells me whether a playlist opens as a queue, starts at a chosen entry, and whether a Mix works.")
		const pl = "PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"
		runTries(yt, []deepTry{
			{"playlist, third entry: list=<id>&index=3 (should start on entry 3, not entry 1)", "text/plain", "list=" + pl + "&index=3"},
			{"playlist, entry as a video: v=<id>&list=<id>&index=2", "text/plain", "v=jNQXAC9IVRw&list=" + pl + "&index=2"},
			{"playlist, form-encoded: list=<id>", "application/x-www-form-urlencoded", "list=" + pl},
			{"playlist with a start time: list=<id>&t=10", "text/plain", "list=" + pl + "&t=10"},
			{"Mix (auto-generated, starts with RD): v=<id>&list=RD<id>", "text/plain", "v=jNQXAC9IVRw&list=RDjNQXAC9IVRw"},
		})
		fmt.Println("    For each, tell me: did it start playing, did it show a queue or 'Up next' list, and which entry did it start on?")

		fmt.Println("\n    Your own playlist (optional). On youtube.com open any PUBLIC playlist and copy its address (or the code after list=,")
		fmt.Println("    which starts with PL). Press Enter to skip.")
		own := ask("    Address or code: ", "")
		if m := regexp.MustCompile(`(?:list=)?\b((?:PL|OL|UU|FL|LL)[A-Za-z0-9_-]{10,})`).FindStringSubmatch(own); m != nil {
			runTries(yt, []deepTry{
				{"your playlist: list=<id>", "text/plain", "list=" + m[1]},
				{"your playlist, second entry: list=<id>&index=2", "text/plain", "list=" + m[1] + "&index=2"},
			})
		} else if own != "" {
			fmt.Println("    No playlist code found in that, skipped.")
		}
	} else {
		fmt.Println("\n=== PART 2: YouTube is not in the list, skipped.")
	}

	// ---------------------------------------------------------------- Part 3: Prime Video
	if pv := find("prime", "amazon", "6010"); pv != nil {
		fmt.Println("\n=== PART 3: Amazon Prime Video. Optional.")
		fmt.Println("    Needs a title. On the Amazon website open any movie or show's page and copy its address (or its 10-character code,")
		fmt.Println("    which starts with B0 and sits after /dp/ or /detail/ in the address). Press Enter to skip.")
		link := ask("    Address or code: ", "")
		if m := regexp.MustCompile(`\b(B0[A-Z0-9]{8})\b`).FindString(link); m != "" {
			runTries(pv, []deepTry{
				{"asin=<code>", "application/x-www-form-urlencoded", "asin=" + m},
				{"a watch.amazon.com link", "text/plain", "https://watch.amazon.com/detail?asin=" + m},
				{"contentId=<code>&contentType=video", "application/x-www-form-urlencoded", "contentId=" + m + "&contentType=video"},
			})
		} else {
			fmt.Println("    No 10-character B0... code found, skipped.")
		}
	} else {
		fmt.Println("\n=== PART 3: Prime Video is not in the list, skipped.")
	}

	// ---------------------------------------------------------------- Part 3b: Netflix, only when signed in
	if nf := find("netflix", "nrdp"); nf != nil && askYN("\nIs Netflix SIGNED IN on this player? (Last time it was not, which made the Netflix test useless.)", false) {
		fmt.Println("\n=== PART 3b: Netflix. The title id is only an example. A 'title not available' message on the TV still counts as the deep link WORKING.")
		runTries(nf, []deepTry{
			{"title id in a Netflix-style catalog link", "application/x-www-form-urlencoded", "source_type=4&m=http://api-global.netflix.com/catalog/titles/movies/70143836"},
			{"just a watch URL", "text/plain", "https://www.netflix.com/watch/70143836"},
		})
	}

	// ---------------------------------------------------------------- Part 4: your own tries
	fmt.Println("\n=== PART 4: your own tries. Optional. Any other app or payload you want to test.")
	for {
		fmt.Println("  Apps:")
		for i, a := range apps {
			fmt.Printf("    %d  %s\n", i+1, a.name)
		}
		pick := ask("  Number of the app to try (Enter alone to finish): ", "")
		if pick == "" {
			break
		}
		n := 0
		fmt.Sscanf(pick, "%d", &n)
		if n < 1 || n > len(apps) {
			fmt.Println("  not a number from the list")
			continue
		}
		payload := ask("  Payload to send in the body: ", "")
		runTries(&apps[n-1], []deepTry{{"your payload", "text/plain", payload}})
	}
	fmt.Println("\n##### end of deep-link test")
}
