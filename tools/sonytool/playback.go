package main

// playback: a guided, read-only test of what the control port reports DURING playback and what the
// history list and text entry do. It follows up the notify report: UPnP events turned out to be
// useless, so the open questions are (1) does getStatus carry a position / duration, (2) what does
// the history list hold, (3) does sendText work when a NATIVE player text box is open, and (4) is
// there any read-only information page (versions, network). Saves everything to Downloads.
// Run from the shell:  playback

import (
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func cmdPlayback(_ []string) {
	if !needHost() {
		return
	}
	if cfg.PIN == "" {
		fmt.Println("Not paired yet. Run:  pair   then:  pair <pin>   and then run playback again.")
		return
	}

	path := filepath.Join(downloadsDir(), "sony-bluray-playback-"+time.Now().Format("20060102-150405")+".txt")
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

	fmt.Println("##### Playback / history / text test   tool version", toolVersion, "  ", time.Now().Format(time.RFC3339))
	fmt.Println("host:", cfg.Host)
	fmt.Println("This only reads information. You press a few buttons on the remote when asked.")

	snap := func(label string) {
		fmt.Printf("\n  [%s] %s\n", time.Now().Format("15:04:05"), label)
		for _, p := range []string{"/getStatus", "/getContentInformation", "/getHistoryList?class=video"} {
			code, body, err := cersGet(p, true)
			if err != nil {
				fmt.Printf("    %s error: %v\n", p, err)
				continue
			}
			fmt.Printf("    %s HTTP %d\n      %s\n", p, code, clip(strings.Join(strings.Fields(body), " "), 6000))
		}
		fmt.Printf("    DIAL video player: %q\n", dialStateOf(videoApp))
	}

	// ---------------------------------------------------------------- Part 1: full playback snapshots
	fmt.Println("\n=== PART 1: full getStatus / getContentInformation while playing (nothing is cut off this time)")
	fmt.Println("Use a DISC that has chapters if you can (a Blu-ray or DVD movie). An app works too, but say which one.")
	fmt.Printf("  Which disc or app is it? %s\n", ask("  > ", "(not said)"))
	fmt.Println("\n--- STEP: Stop playback and go to the HOME screen")
	pause("Do it, then")
	snap("at home / stopped")
	fmt.Println("\n--- STEP: Start the disc or app and let it PLAY for about 30 seconds")
	pause("When it is playing, then")
	snap("playing (first look)")
	fmt.Println("\n  waiting 15 s, to see whether a position counter moves...")
	time.Sleep(15 * time.Second)
	snap("playing (15 s later)")
	fmt.Println("\n--- STEP: Press PAUSE")
	pause("Do it, then")
	snap("paused")
	fmt.Println("\n--- STEP: Press NEXT CHAPTER (or skip forward) once, then let it play a few seconds")
	pause("Do it, then")
	snap("after chapter skip")
	fmt.Println("\n--- STEP: Press STOP once (stay inside the disc menu, do NOT go home)")
	pause("Do it, then")
	snap("stopped, still on the disc")
	save()

	// ---------------------------------------------------------------- Part 2: history list classes
	fmt.Println("\n=== PART 2: getHistoryList class values (it answered 200 only with class=video before)")
	for _, c := range []string{"video", "audio", "music", "photo", "image", "app", "application", "game", "network", "disc", "movie", "all", "other"} {
		code, body, err := cersGet("/getHistoryList?class="+c, true)
		if err != nil {
			fmt.Printf("  class=%-12s error: %v\n", c, err)
		} else {
			fmt.Printf("  class=%-12s HTTP %d  %s\n", c, code, clip(strings.Join(strings.Fields(body), " "), 800))
		}
		time.Sleep(400 * time.Millisecond)
	}
	save()

	// ---------------------------------------------------------------- Part 3: text entry, native box
	fmt.Println("\n=== PART 3: typing text into a NATIVE player text box. Optional.")
	fmt.Println("Last time an app's own keyboard was open and the player answered 'not available' (503).")
	fmt.Println("This time open a keyboard that belongs to the PLAYER ITSELF: on the player's Home screen choose")
	fmt.Println("Setup > Network Settings > Wireless/Network name or password (or any 'enter name' / 'search' box")
	fmt.Println("in the player's own menus). Do NOT confirm anything. It sends the word 'sonytest' and nothing else.")
	if askYN("Is a player-owned text box open on the TV now? Run this part?", false) {
		show := func(label string) {
			code, body, err := cersGet("/getText", true)
			if err != nil {
				fmt.Printf("  getText %-12s error: %v\n", label, err)
			} else {
				fmt.Printf("  getText %-12s HTTP %d  %s\n", label, code, clip(body, 300))
			}
		}
		show("(before)")
		base := fmt.Sprintf("http://%s:%d/sendText", cfg.Host, portCERS)
		tries := []struct {
			label, method, url, ctype, body string
		}{
			{"GET ?text=", "GET", base + "?text=sonytest", "", ""},
			{"GET ?value=", "GET", base + "?value=sonytest", "", ""},
			{"GET ?string=", "GET", base + "?string=sonytest", "", ""},
			{"POST form", "POST", base, "application/x-www-form-urlencoded", "text=sonytest"},
			{"POST xml", "POST", base, "text/xml", "<?xml version=\"1.0\"?><text>sonytest</text>"},
		}
		for _, t := range tries {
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
				fmt.Printf("  sendText %-14s error: %v\n", t.label, err)
			} else {
				fmt.Printf("  sendText %-14s HTTP %d  %s\n", t.label, code, clip(body, 200))
			}
			time.Sleep(time.Second)
			show("(after)")
			if code == 200 {
				break
			}
		}
		fmt.Println("  Look at the TV. What text, if any, appeared in the box? (any answer helps)")
		fmt.Printf("  You said: %s\n", ask("  > ", "(nothing typed)"))
		fmt.Println("  (clear the text box by hand and back out of the menu)")
	}
	save()

	// ---------------------------------------------------------------- Part 4: read-only info pages
	fmt.Println("\n=== PART 4: looking for read-only information pages on the control port (paired). 404s are only counted.")
	notFound := 0
	for _, p := range []string{
		"/getVersion", "/getFirmwareVersion", "/getSoftwareVersion", "/getSystemVersion", "/version", "/getInfo", "/info",
		"/getDeviceInfo", "/getDeviceStatus", "/getPlayerInfo", "/getSystemStatus", "/getNetworkInfo", "/getNetworkStatus",
		"/getNetworkSettings", "/getSettings", "/getSetting", "/getSettingList", "/getCapability", "/getCapabilities",
		"/getServiceList", "/getServices", "/getApplicationList", "/getDiscInformation", "/getDiscInfo", "/getMediaInfo",
		"/getPlaybackInfo", "/getPlayStatus", "/getAudioInformation", "/getVideoInformation", "/getOutputInformation",
		"/getHdmiStatus", "/getHdmiInformation", "/getTimeInformation", "/getAvailableActions", "/getContentList",
		"/getBrowseList", "/getRootList", "/getTitleList", "/getChapterList",
	} {
		code, body, err := cersGet(p, true)
		switch {
		case err != nil:
			fmt.Printf("  %-26s error: %v\n", p, err)
		case code == 404:
			notFound++
		default:
			fmt.Printf("  %-26s HTTP %d  %s\n", p, code, clip(strings.Join(strings.Fields(body), " "), 800))
		}
		time.Sleep(300 * time.Millisecond)
	}
	fmt.Printf("  (%d names answered 404)\n", notFound)

	fmt.Println("\n##### end of playback test")
}
