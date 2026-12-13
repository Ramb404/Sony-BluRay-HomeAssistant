package main

// whichapp: which app is open? Saves the full getStatus / getContentInformation and the DIAL state of EVERY app while you
// open apps one after another, to see whether the player names the current app anywhere.
// dlna: what the player's network-playback (DLNA) side can do: services, supported formats, optional test playback of a
// network video (position and duration come from here if the player reports them).
// Both save a file to Downloads. Run from the shell:  whichapp   or   dlna

import (
	"fmt"
	"html"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

// beginCapture mirrors everything printed into a file in Downloads. finish() saves and restores the screen.
func beginCapture(prefix string) (save func(), finish func(), path string, ok bool) {
	path = filepath.Join(downloadsDir(), prefix+time.Now().Format("20060102-150405")+".txt")
	orig := os.Stdout
	rp, wp, err := os.Pipe()
	if err != nil {
		fmt.Println("cannot capture output:", err)
		return nil, nil, "", false
	}
	var cap capture
	os.Stdout = wp
	done := make(chan struct{})
	go func() { _, _ = io.Copy(io.MultiWriter(orig, &cap), rp); close(done) }()
	save = func() {
		time.Sleep(50 * time.Millisecond)
		cap.mu.Lock()
		txt := cap.buf.String()
		cap.mu.Unlock()
		_ = os.WriteFile(path, []byte(strings.ReplaceAll(mask(strings.ReplaceAll(txt, "\r\n", "\n")), "\n", "\r\n")), 0o644)
	}
	finish = func() {
		save()
		_ = wp.Close()
		<-done
		os.Stdout = orig
		fmt.Println("\nSaved to:", path)
		fmt.Println("Please send that file back.")
	}
	return save, finish, path, true
}

type dialApp struct{ id, name string }

func listDialApps() ([]dialApp, error) {
	_, body, err := req("GET", fmt.Sprintf("http://%s:%d/appslist", cfg.Host, portDIAL), nil, nil)
	if err != nil {
		return nil, err
	}
	var apps []dialApp
	for _, blk := range regexp.MustCompile(`(?s)<app\b.*?</app>`).FindAllString(body, -1) {
		apps = append(apps, dialApp{tagVal(blk, "id"), tagVal(blk, "name")})
	}
	return apps, nil
}

func cmdWhichApp(_ []string) {
	if !needHost() {
		return
	}
	if cfg.PIN == "" {
		fmt.Println("Not paired yet. Run:  pair   then:  pair <pin>   and then run whichapp again.")
		return
	}
	save, finish, _, ok := beginCapture("sony-bluray-apps-")
	if !ok {
		return
	}
	defer finish()

	fmt.Println("##### Current-app test   tool version", toolVersion, "  ", time.Now().Format(time.RFC3339))
	fmt.Println("host:", cfg.Host)
	fmt.Println("This only reads information. You open apps on the player with the remote when asked.")
	apps, err := listDialApps()
	if err != nil {
		fmt.Println("The player did not answer the app list:", err)
		return
	}

	snap := func(label string) {
		fmt.Printf("\n  [%s] %s\n", time.Now().Format("15:04:05"), label)
		for _, p := range []string{"/getStatus", "/getContentInformation"} {
			code, body, err := cersGet(p, true)
			if err != nil {
				fmt.Printf("    %s error: %v\n", p, err)
				continue
			}
			fmt.Printf("    %s HTTP %d\n      %s\n", p, code, clip(strings.Join(strings.Fields(body), " "), 4000))
		}
		var states []string
		for _, a := range apps {
			s := dialStateOf(a.id)
			if s != "stopped" {
				states = append(states, fmt.Sprintf("%s=%s", a.name, s))
			}
			time.Sleep(250 * time.Millisecond)
		}
		if len(states) == 0 {
			states = []string{"every app reports stopped"}
		}
		fmt.Printf("    DIAL apps not stopped: %s\n", strings.Join(states, ", "))
	}

	fmt.Println("\n--- STEP: Go to the player's HOME screen (nothing open)")
	pause("Do it, then")
	snap("home screen")
	save()
	for {
		name := ask("\nOpen an app on the player (Netflix, YouTube, Prime Video, Spotify, Music Player, any other) and let it load.\nType its name here, or press Enter alone to finish: ", "")
		if name == "" {
			break
		}
		time.Sleep(3 * time.Second)
		snap("app open: " + name)
		fmt.Println("\n--- If something is playing in the app, press PAUSE once and wait 2 seconds.")
		pause("Do it (or skip it), then")
		snap("app open: " + name + " (after a pause press, if you did one)")
		fmt.Println("--- Press HOME on the remote to close the app before the next one.")
		save()
	}
	fmt.Println("\n##### end of current-app test")
}

func soapCall(path, svc, action, args string) (int, string, error) {
	inner := `<u:` + action + ` xmlns:u="` + svc + `">` + args + `</u:` + action + `>`
	return soap(portDMR, path, svc, action, inner, false)
}

func cmdDlna(_ []string) {
	if !needHost() {
		return
	}
	save, finish, _, ok := beginCapture("sony-bluray-dlna-")
	if !ok {
		return
	}
	defer finish()

	const (
		avt = "urn:schemas-upnp-org:service:AVTransport:1"
		rcs = "urn:schemas-upnp-org:service:RenderingControl:1"
		cm  = "urn:schemas-upnp-org:service:ConnectionManager:1"
	)
	fmt.Println("##### Network playback (DLNA) test   tool version", toolVersion, "  ", time.Now().Format(time.RFC3339))
	fmt.Println("host:", cfg.Host)
	fmt.Println("Parts 1 to 3 only read information. Part 4 is optional: it asks the player to play a video from the network.")

	fmt.Println("\n=== PART 1: the player's DLNA description and the actions each service offers")
	code, body, err := req("GET", fmt.Sprintf("http://%s:%d/dmr.xml", cfg.Host, portDMR), nil, nil)
	if err != nil {
		fmt.Println("  The player did not answer:", err)
		return
	}
	fmt.Printf("  /dmr.xml HTTP %d\n  %s\n", code, clip(pretty(body), 6000))
	for _, blk := range regexp.MustCompile(`(?s)<service>.*?</service>`).FindAllString(body, -1) {
		scpd := tagVal(blk, "SCPDURL")
		fmt.Printf("\n  service %s  control %s\n", tagVal(blk, "serviceType"), tagVal(blk, "controlURL"))
		if scpd == "" {
			continue
		}
		c, b, err := req("GET", fmt.Sprintf("http://%s:%d%s", cfg.Host, portDMR, scpd), nil, nil)
		if err != nil || c != 200 {
			fmt.Printf("    description %s: HTTP %d %v\n", scpd, c, err)
			continue
		}
		var names []string
		for _, m := range regexp.MustCompile(`(?s)<action>\s*<name>([^<]+)</name>`).FindAllStringSubmatch(b, -1) {
			names = append(names, m[1])
		}
		fmt.Printf("    actions: %s\n", strings.Join(names, ", "))
		time.Sleep(300 * time.Millisecond)
	}
	save()

	fmt.Println("\n=== PART 2: file formats the player says it can play (ConnectionManager)")
	if c, b, err := soapCall("/upnp/control/ConnectionManager", cm, "GetProtocolInfo", ""); err != nil {
		fmt.Println("  error:", err)
	} else {
		b = html.UnescapeString(b)
		fmt.Printf("  HTTP %d\n", c)
		for _, item := range strings.Split(tagVal(b, "Sink"), ",") {
			if strings.TrimSpace(item) != "" {
				fmt.Println("   ", strings.TrimSpace(item))
			}
		}
	}
	save()

	fmt.Println("\n=== PART 3: other read-only answers")
	for _, q := range []struct{ path, svc, action, args string }{
		{"/upnp/control/AVTransport", avt, "GetDeviceCapabilities", "<InstanceID>0</InstanceID>"},
		{"/upnp/control/AVTransport", avt, "GetTransportSettings", "<InstanceID>0</InstanceID>"},
		{"/upnp/control/AVTransport", avt, "GetCurrentTransportActions", "<InstanceID>0</InstanceID>"},
		{"/upnp/control/RenderingControl", rcs, "ListPresets", "<InstanceID>0</InstanceID>"},
		{"/upnp/control/ConnectionManager", cm, "GetCurrentConnectionIDs", ""},
	} {
		c, b, err := soapCall(q.path, q.svc, q.action, q.args)
		if err != nil {
			fmt.Printf("  %-28s error: %v\n", q.action, err)
		} else {
			fmt.Printf("  %-28s HTTP %d  %s\n", q.action, c, clip(strings.Join(strings.Fields(html.UnescapeString(b)), " "), 500))
		}
		time.Sleep(300 * time.Millisecond)
	}
	save()

	fmt.Println("\n=== PART 4: play a network video on the player. Optional.")
	fmt.Println("The PLAYER downloads the video itself, so it needs to reach the address. Put the player on its HOME screen first.")
	fmt.Println("Use a video address on your own network (http://...) if you have one. Pressing Enter uses a public Google sample")
	fmt.Println("clip (Big Buck Bunny, an open Blender film) over the internet. It plays for about 25 seconds and is then stopped.")
	if !askYN("Run this part?", false) {
		return
	}
	const sample = "http://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4"
	url := ask("Video address (Enter for the sample): ", sample)
	meta := `<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">` +
		`<item id="1" parentID="0" restricted="1"><dc:title>sonytest</dc:title><upnp:class>object.item.videoItem</upnp:class>` +
		`<res protocolInfo="http-get:*:video/mp4:*">` + html.EscapeString(url) + `</res></item></DIDL-Lite>`
	set := func(metadata string) (int, string, error) {
		return soapCall("/upnp/control/AVTransport", avt, "SetAVTransportURI",
			"<InstanceID>0</InstanceID><CurrentURI>"+html.EscapeString(url)+"</CurrentURI><CurrentURIMetaData>"+html.EscapeString(metadata)+"</CurrentURIMetaData>")
	}
	c, b, err := set("")
	fmt.Printf("  SetAVTransportURI (no metadata)      HTTP %d  %v %s\n", c, err, clip(strings.Join(strings.Fields(html.UnescapeString(b)), " "), 300))
	if err != nil || c != 200 {
		c, b, err = set(meta)
		fmt.Printf("  SetAVTransportURI (with metadata)    HTTP %d  %v %s\n", c, err, clip(strings.Join(strings.Fields(html.UnescapeString(b)), " "), 300))
	}
	if err == nil && c == 200 {
		c, b, err = soapCall("/upnp/control/AVTransport", avt, "Play", "<InstanceID>0</InstanceID><Speed>1</Speed>")
		fmt.Printf("  Play                                 HTTP %d  %v %s\n", c, err, clip(strings.Join(strings.Fields(html.UnescapeString(b)), " "), 300))
		for i := 0; i < 9; i++ {
			time.Sleep(3 * time.Second)
			_, ti, _ := soapCall("/upnp/control/AVTransport", avt, "GetTransportInfo", "<InstanceID>0</InstanceID>")
			_, pi, _ := soapCall("/upnp/control/AVTransport", avt, "GetPositionInfo", "<InstanceID>0</InstanceID>")
			fmt.Printf("  [%2d s] state=%s status=%s  position=%s duration=%s  dial=%s\n", (i+1)*3,
				tagVal(ti, "CurrentTransportState"), tagVal(ti, "CurrentTransportStatus"),
				tagVal(pi, "RelTime"), tagVal(pi, "TrackDuration"), dialStateOf(videoApp))
		}
		c, b, err = soapCall("/upnp/control/AVTransport", avt, "Stop", "<InstanceID>0</InstanceID>")
		fmt.Printf("  Stop                                 HTTP %d  %v %s\n", c, err, clip(strings.Join(strings.Fields(html.UnescapeString(b)), " "), 200))
	}
	fmt.Printf("  What did you see on the TV (a video, an error message, nothing)? %s\n", ask("  > ", "(no answer)"))
	fmt.Println("  Press HOME on the remote to return to the Home screen.")
	fmt.Println("\n##### end of network playback test")
}
