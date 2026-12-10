package main

// extras: the two checks that the playback test could not finish. (1) A read-only scan for information
// pages on the control port, run FIRST while nothing is open on the TV. (2) Typing text into one or more
// on-screen keyboards, one after another, so a keyboard that belongs to an app or to the player can be
// compared. Saves everything to Downloads. Run from the shell:  extras

import (
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func cmdExtras(_ []string) {
	if !needHost() {
		return
	}
	if cfg.PIN == "" {
		fmt.Println("Not paired yet. Run:  pair   then:  pair <pin>   and then run extras again.")
		return
	}
	path := filepath.Join(downloadsDir(), "sony-bluray-extras-"+time.Now().Format("20060102-150405")+".txt")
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

	fmt.Println("##### Extras test   tool version", toolVersion, "  ", time.Now().Format(time.RFC3339))
	fmt.Println("host:", cfg.Host)
	fmt.Println("This only reads information, except part 2 which types the word 'sonytest' into a text box you open.")

	// ---------------------------------------------------------------- Part 1: info pages (nothing open on the TV)
	fmt.Println("\n=== PART 1: read-only information pages on the control port. Leave the player on its HOME screen.")
	pause("Ready?")
	short := &http.Client{Timeout: 4 * time.Second}
	get := func(p string) (int, string, error) {
		r, _ := http.NewRequest("GET", fmt.Sprintf("http://%s:%d%s", cfg.Host, portCERS, p), http.NoBody)
		for k, v := range cersHeaders() {
			r.Header[k] = []string{v}
		}
		resp, err := short.Do(r)
		if err != nil {
			return 0, "", err
		}
		b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<16))
		resp.Body.Close()
		return resp.StatusCode, string(b), nil
	}
	if c, _, err := get("/getStatus"); err != nil || c != 200 {
		fmt.Printf("  The player did not answer a plain /getStatus (%v, HTTP %d). Check it is on the Home screen and run again.\n", err, c)
		return
	}
	notFound, errs := 0, 0
	for _, p := range []string{
		"/getVersion", "/getFirmwareVersion", "/getSoftwareVersion", "/getSystemVersion", "/version", "/getInfo", "/info",
		"/getDeviceInfo", "/getDeviceStatus", "/getPlayerInfo", "/getSystemStatus", "/getNetworkInfo", "/getNetworkStatus",
		"/getNetworkSettings", "/getSettings", "/getSetting", "/getSettingList", "/getCapability", "/getCapabilities",
		"/getServiceList", "/getServices", "/getApplicationList", "/getDiscInformation", "/getDiscInfo", "/getMediaInfo",
		"/getPlaybackInfo", "/getPlayStatus", "/getAudioInformation", "/getVideoInformation", "/getOutputInformation",
		"/getHdmiStatus", "/getHdmiInformation", "/getTimeInformation", "/getAvailableActions", "/getContentList",
		"/getBrowseList", "/getRootList", "/getTitleList", "/getChapterList",
	} {
		code, body, err := get(p)
		switch {
		case err != nil:
			errs++
			fmt.Printf("  %-26s error: %v\n", p, err)
		case code == 404:
			notFound++
		default:
			fmt.Printf("  %-26s HTTP %d  %s\n", p, code, clip(strings.Join(strings.Fields(body), " "), 800))
		}
		time.Sleep(300 * time.Millisecond)
	}
	fmt.Printf("  (%d names answered 404, %d errors)\n", notFound, errs)
	save()

	// ---------------------------------------------------------------- Part 2: text boxes
	fmt.Println("\n=== PART 2: typing text into on-screen keyboards. Optional.")
	fmt.Println("You can try several keyboards one after another. For each one: open a search or name box that shows a")
	fmt.Println("keyboard, do NOT confirm anything, answer here, then back out on the remote before the next one.")
	fmt.Println("Ideas: the YouTube or Netflix search box, and any 'name' or 'search' box in the player's own menus.")
	fmt.Println("AVOID Network Settings > Wireless: it takes the player off the network and nothing can be tested.")
	for n := 1; ; n++ {
		label := ask(fmt.Sprintf("\nKeyboard %d: what is it (for example 'YouTube search')? Press Enter alone to finish: ", n), "")
		if label == "" {
			break
		}
		fmt.Printf("\n--- Keyboard %d: %s\n", n, label)
		show := func(when string) {
			code, body, err := get("/getText")
			if err != nil {
				fmt.Printf("  getText %-9s error: %v\n", when, err)
			} else {
				fmt.Printf("  getText %-9s HTTP %d  %s\n", when, code, clip(strings.Join(strings.Fields(body), " "), 300))
			}
		}
		show("before")
		base := fmt.Sprintf("http://%s:%d/sendText", cfg.Host, portCERS)
		for _, t := range []struct{ label, method, url, ctype, body string }{
			{"GET ?text=", "GET", base + "?text=sonytest", "", ""},
			{"GET ?value=", "GET", base + "?value=sonytest", "", ""},
			{"POST form", "POST", base, "application/x-www-form-urlencoded", "text=sonytest"},
			{"POST xml", "POST", base, "text/xml", "<?xml version=\"1.0\"?><text>sonytest</text>"},
		} {
			h := cersHeaders()
			if t.ctype != "" {
				h["Content-Type"] = t.ctype
			}
			var b []byte
			if t.body != "" {
				b = []byte(t.body)
			}
			code, body, err := req(t.method, t.url, h, b)
			if err != nil {
				fmt.Printf("  sendText %-12s error: %v\n", t.label, err)
				fmt.Println("  (the player stopped answering, so stop here for this keyboard)")
				break
			}
			fmt.Printf("  sendText %-12s HTTP %d  %s\n", t.label, code, clip(body, 200))
			time.Sleep(time.Second)
			show("after")
			if code == 200 {
				break
			}
		}
		fmt.Printf("  What appeared in the box on the TV? %s\n", ask("  > ", "(nothing typed)"))
		save()
	}
	fmt.Println("\n##### end of extras test")
}
