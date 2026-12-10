package main

// notify: a guided test of the player's "Notification" feature. getSystemInformation lists
// <function name="Notification"/> but nothing says what it is. This tries the likely candidates
// (standard UPnP event subscriptions, getStatus variants that might wait for a change, and some
// endpoint names) and saves everything to Downloads. It only reads and subscribes; it presses no
// buttons itself. Run from the shell:  notify

import (
	"fmt"
	"html"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

type evTarget struct {
	name string
	port int
	path string
}

var evTargets = []evTarget{
	{"AVTransport", portDMR, "/upnp/event/AVTransport"},
	{"RenderingControl", portDMR, "/upnp/event/RenderingControl"},
	{"ConnectionManager", portDMR, "/upnp/event/ConnectionManager"},
	{"DIAL", 50201, "/dial/event"},
}

func cmdNotify(_ []string) {
	if !needHost() {
		return
	}
	if cfg.PIN == "" {
		fmt.Println("Not paired yet. Run:  pair   then:  pair <pin>   and then run notify again.")
		return
	}
	ip := localIP()
	if ip == "" {
		fmt.Println("could not work out this PC's LAN address")
		return
	}

	// Mirror everything printed to a file in Downloads (same trick as the full report).
	path := filepath.Join(downloadsDir(), "sony-bluray-notify-"+time.Now().Format("20060102-150405")+".txt")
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

	fmt.Println("##### Notification feature test   tool version", toolVersion, "  ", time.Now().Format(time.RFC3339))
	fmt.Println("host:", cfg.Host, "  this PC:", ip)
	fmt.Println("This only reads information and listens. It presses no buttons. You press a few on the remote when asked.")
	fmt.Println("If Windows asks about the firewall, allow sonytool on PRIVATE networks (the player has to call this PC back).")

	// ---------------------------------------------------------------- Part 1: UPnP events
	fmt.Println("\n=== PART 1: UPnP event subscriptions (standard way a player pushes changes)")
	var mu sync.Mutex
	counts := map[string]int{}
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(io.LimitReader(r.Body, 1<<20))
		name := strings.Trim(r.URL.Path, "/")
		mu.Lock()
		counts[name]++
		mu.Unlock()
		fmt.Printf("\n[%s] EVENT from %s  %s seq=%s\n  %s\n", time.Now().Format("15:04:05"), name, r.Method,
			r.Header.Get("SEQ"), clip(pretty(html.UnescapeString(string(b))), 1500))
		w.WriteHeader(200)
	})}
	ln, err := net.Listen("tcp4", ":0")
	if err != nil {
		fmt.Println("cannot listen:", err)
		return
	}
	cbPort := ln.Addr().(*net.TCPAddr).Port
	go func() { _ = srv.Serve(ln) }()
	defer srv.Close()

	sids := map[string]string{}
	for _, t := range evTargets {
		url := fmt.Sprintf("http://%s:%d%s", cfg.Host, t.port, t.path)
		r, _ := http.NewRequest("SUBSCRIBE", url, http.NoBody)
		r.Header["CALLBACK"] = []string{fmt.Sprintf("<http://%s:%d/%s>", ip, cbPort, t.name)}
		r.Header["NT"] = []string{"upnp:event"}
		r.Header["TIMEOUT"] = []string{"Second-900"}
		resp, err := hc.Do(r)
		if err != nil {
			fmt.Printf("  SUBSCRIBE %-18s error: %v\n", t.name, err)
			continue
		}
		_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 1<<16))
		resp.Body.Close()
		fmt.Printf("  SUBSCRIBE %-18s HTTP %d  SID=%s  TIMEOUT=%s\n", t.name, resp.StatusCode, resp.Header.Get("SID"), resp.Header.Get("TIMEOUT"))
		if resp.StatusCode == 200 && resp.Header.Get("SID") != "" {
			sids[url] = resp.Header.Get("SID")
		}
		time.Sleep(400 * time.Millisecond)
	}
	if len(sids) == 0 {
		fmt.Println("  No subscription was accepted, so no UPnP events are available from this player.")
	} else {
		fmt.Println("  waiting 4 s for the first (initial state) events...")
		time.Sleep(4 * time.Second)
		mu.Lock()
		n := len(counts)
		mu.Unlock()
		if n == 0 {
			fmt.Println("  !! Subscriptions were accepted but NO event arrived. Either the player sends none, or the firewall blocked them.")
		}
		steps := []string{
			"Start a disc or an app and wait until it is PLAYING (use the remote)",
			"Press PAUSE on the remote",
			"Press PLAY on the remote",
			"Press STOP, then HOME, on the remote",
		}
		for _, s := range steps {
			fmt.Printf("\n--- STEP: %s\n", s)
			pause("Do it, wait 2 seconds, then")
			time.Sleep(2 * time.Second)
			notifySample()
			save()
		}
		mu.Lock()
		fmt.Printf("\nEvents received per service: %v\n", counts)
		mu.Unlock()
		for url, sid := range sids {
			u, _ := http.NewRequest("UNSUBSCRIBE", url, http.NoBody)
			u.Header["SID"] = []string{sid}
			if rr, err := hc.Do(u); err == nil {
				rr.Body.Close()
			}
		}
		fmt.Println("(unsubscribed)")
	}
	save()

	// ---------------------------------------------------------------- Part 2: getStatus variants
	fmt.Println("\n=== PART 2: does any getStatus variant wait for a change? (about a minute)")
	fmt.Println("If you like, press PAUSE and PLAY once on the remote during this part.")
	long := &http.Client{Timeout: 12 * time.Second}
	variants := []string{"/getStatus", "/getStatus?timeout=10", "/getStatus?longPolling=true", "/getStatus?notify=true", "/getStatus?wait=true", "/getStatus?event=true"}
	for _, v := range variants {
		r, _ := http.NewRequest("GET", fmt.Sprintf("http://%s:%d%s", cfg.Host, portCERS, v), http.NoBody)
		for k, val := range cersHeaders() {
			r.Header[k] = []string{val}
		}
		t0 := time.Now()
		resp, err := long.Do(r)
		el := time.Since(t0).Round(100 * time.Millisecond)
		if err != nil {
			fmt.Printf("  %-32s after %-6v error: %v\n", v, el, err)
		} else {
			b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<16))
			resp.Body.Close()
			fmt.Printf("  %-32s after %-6v HTTP %d  %s\n", v, el, resp.StatusCode, clip(string(b), 160))
		}
		time.Sleep(time.Second)
	}
	fmt.Println("  (a variant that took much longer than plain /getStatus, or whose answer changed, is waiting for something)")
	save()

	// ---------------------------------------------------------------- Part 3: endpoint names
	fmt.Println("\n=== PART 3: endpoint names on the control port (paired). Anything that is not 404 is interesting.")
	for _, p := range []string{"/notification", "/getNotification", "/notify", "/subscribe", "/unsubscribe", "/events", "/event", "/getEvent",
		"/poll", "/longpoll", "/getNotificationList", "/registerNotification", "/getChangeList"} {
		code, body, err := cersGet(p, true)
		switch {
		case err != nil:
			fmt.Printf("  %-24s error: %v\n", p, err)
		case code == 404:
			fmt.Printf("  %-24s 404\n", p)
		default:
			fmt.Printf("  %-24s HTTP %d  %s\n", p, code, clip(body, 120))
		}
		time.Sleep(400 * time.Millisecond)
	}
	save()

	// ---------------------------------------------------------------- Part 4: history list
	fmt.Println("\n=== PART 4: getHistoryList (answered HTTP 400 on the UBP-X700 with no parameters; read-only, paired)")
	for _, p := range []string{"/getHistoryList", "/getHistoryList?type=video", "/getHistoryList?type=app", "/getHistoryList?count=5",
		"/getHistoryList?start=0&count=5", "/getHistoryList?class=video", "/getHistoryList?source=BD"} {
		code, body, err := cersGet(p, true)
		if err != nil {
			fmt.Printf("  %-40s error: %v\n", p, err)
		} else {
			fmt.Printf("  %-40s HTTP %d  %s\n", p, code, clip(body, 300))
		}
		time.Sleep(500 * time.Millisecond)
	}
	save()

	// ---------------------------------------------------------------- Part 5: sending text
	fmt.Println("\n=== PART 5: typing text into the player (getText / sendText). Optional.")
	fmt.Println("This sends the word 'sonytest' to the player. It only does something if a text box is open on the player.")
	if askYN("Open an on-screen keyboard now (for example the YouTube or Netflix search box), then answer. Run this part?", false) {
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
			{"POST form", "POST", base, "application/x-www-form-urlencoded", "text=sonytest"},
			{"POST plain", "POST", base, "text/plain", "sonytest"},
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
				fmt.Printf("  sendText %-12s error: %v\n", t.label, err)
			} else {
				fmt.Printf("  sendText %-12s HTTP %d  %s\n", t.label, code, clip(body, 200))
			}
			time.Sleep(time.Second)
			show("(after)")
		}
		fmt.Println("  Look at the TV. What text, if any, appeared in the box? (any answer helps)")
		fmt.Printf("  You said: %s\n", ask("  > ", "(nothing typed)"))
	}

	fmt.Println("\n##### end of notify test")
}

// notifySample prints what the polling interfaces say right now, to compare with the events.
func notifySample() {
	fmt.Printf("  [%s] polled for comparison:\n", time.Now().Format("15:04:05"))
	if code, body, err := cersGet("/getStatus", true); err == nil {
		fmt.Printf("    getStatus HTTP %d: %s\n", code, clip(body, 300))
	} else {
		fmt.Println("    getStatus error:", err)
	}
	for _, act := range []string{"GetTransportInfo", "GetPositionInfo", "GetMediaInfo"} {
		inner := `<u:` + act + ` xmlns:u="` + avtSvc + `"><InstanceID>0</InstanceID></u:` + act + `>`
		if code, body, err := soap(portDMR, "/upnp/control/AVTransport", avtSvc, act, inner, false); err == nil {
			fmt.Printf("    AVTransport %s HTTP %d: %s\n", act, code, clip(html.UnescapeString(body), 400))
		} else {
			fmt.Printf("    AVTransport %s error: %v\n", act, err)
		}
	}
	for _, act := range []string{"GetVolume", "GetMute"} {
		inner := `<u:` + act + ` xmlns:u="urn:schemas-upnp-org:service:RenderingControl:1"><InstanceID>0</InstanceID><Channel>Master</Channel></u:` + act + `>`
		if code, body, err := soap(portDMR, "/upnp/control/RenderingControl", "urn:schemas-upnp-org:service:RenderingControl:1", act, inner, false); err == nil {
			fmt.Printf("    RenderingControl %s HTTP %d: %s\n", act, code, clip(html.UnescapeString(body), 300))
		} else {
			fmt.Printf("    RenderingControl %s error: %v\n", act, err)
		}
	}
	fmt.Printf("    DIAL video player: %q\n", dialStateOf(videoApp))
}

func dialStateOf(app string) string {
	_, body, err := req("GET", fmt.Sprintf("http://%s:%d/apps/%s", cfg.Host, portDIAL, app), nil, nil)
	if err != nil {
		return "error: " + err.Error()
	}
	return tagVal(body, "state")
}
