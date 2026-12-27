// sonytool - barebones test harness for Sony UBP-X700 (BDP-CE) IP control.
// Single exe, no dependencies. Run with no arguments for an interactive prompt,
// or pass a command directly:  sonytool.exe probe
//
// Everything here is based on the reverse-engineered notes in
// kevinclark/sony-bdp-ip docs/PROTOCOL.md. Nothing is assumed to work until
// you've seen it work on your own player.
package main

import (
	"bufio"
	"bytes"
	"crypto/rand"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"html"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

const (
	portIRCC  = 50001
	portCERS  = 50002
	portDIAL  = 50202
	portDMR   = 52323
	configFn  = "sony-bdp-test.json"
	videoApp  = "com.sony.videoplayer"
	ircSvc    = "urn:schemas-sony-com:service:IRCC:1"
	avtSvc    = "urn:schemas-upnp-org:service:AVTransport:1"
	watchLog  = "sony-bdp-watch.log"
	lastSysFn = "sysinfo-last.xml"
)

// Confirmed on a UBP-X700 per the upstream repo. `cmds` fetches the device's own table.
var ircc = map[string]string{
	"Confirm": "AAAAAwAAHFoAAAA9Aw==", "Up": "AAAAAwAAHFoAAAA5Aw==", "Down": "AAAAAwAAHFoAAAA6Aw==",
	"Right": "AAAAAwAAHFoAAAA8Aw==", "Left": "AAAAAwAAHFoAAAA7Aw==", "Home": "AAAAAwAAHFoAAABCAw==",
	"Options": "AAAAAwAAHFoAAAA/Aw==", "Return": "AAAAAwAAHFoAAABDAw==",
	"Num1": "AAAAAwAAHFoAAAAAAw==", "Num2": "AAAAAwAAHFoAAAABAw==", "Num3": "AAAAAwAAHFoAAAACAw==",
	"Num4": "AAAAAwAAHFoAAAADAw==", "Num5": "AAAAAwAAHFoAAAAEAw==", "Num6": "AAAAAwAAHFoAAAAFAw==",
	"Num7": "AAAAAwAAHFoAAAAGAw==", "Num8": "AAAAAwAAHFoAAAAHAw==", "Num9": "AAAAAwAAHFoAAAAIAw==",
	"Num0": "AAAAAwAAHFoAAAAJAw==", "Power": "AAAAAwAAHFoAAAAVAw==", "Display": "AAAAAwAAHFoAAABBAw==",
	"Audio": "AAAAAwAAHFoAAABkAw==", "SubTitle": "AAAAAwAAHFoAAABjAw==", "Favorites": "AAAAAwAAHFoAAABeAw==",
	"Yellow": "AAAAAwAAHFoAAABpAw==", "Blue": "AAAAAwAAHFoAAABmAw==", "Red": "AAAAAwAAHFoAAABnAw==",
	"Green": "AAAAAwAAHFoAAABoAw==", "Play": "AAAAAwAAHFoAAAAaAw==", "Stop": "AAAAAwAAHFoAAAAYAw==",
	"Pause": "AAAAAwAAHFoAAAAZAw==", "Rewind": "AAAAAwAAHFoAAAAbAw==", "Forward": "AAAAAwAAHFoAAAAcAw==",
	"Prev": "AAAAAwAAHFoAAABXAw==", "Next": "AAAAAwAAHFoAAABWAw==", "Replay": "AAAAAwAAHFoAAAB2Aw==",
	"Advance": "AAAAAwAAHFoAAAB1Aw==", "Angle": "AAAAAwAAHFoAAABlAw==", "TopMenu": "AAAAAwAAHFoAAAAsAw==",
	"PopUpMenu": "AAAAAwAAHFoAAAApAw==", "Eject": "AAAAAwAAHFoAAAAWAw==", "Karaoke": "AAAAAwAAHFoAAABKAw==",
	"Netflix": "AAAAAwAAHFoAAABLAw==", "Mode3D": "AAAAAwAAHFoAAABNAw==",
}

type Config struct {
	Host     string `json:"host"`
	ClientID string `json:"client_id"`
	Name     string `json:"name"`
	PIN      string `json:"pin"`
	MAC      string `json:"mac"`
}

var (
	cfg   Config
	hc    = &http.Client{Timeout: 6 * time.Second}
	stdin = bufio.NewReader(os.Stdin)
)

func baseDir() string {
	if exe, err := os.Executable(); err == nil {
		return filepath.Dir(exe)
	}
	return "."
}

func cfgPath() string { return filepath.Join(baseDir(), configFn) }

func loadCfg() {
	b, err := os.ReadFile(cfgPath())
	if err == nil {
		_ = json.Unmarshal(b, &cfg)
	}
	if cfg.Name == "" {
		cfg.Name = "SonyTest"
	}
	if cfg.ClientID == "" {
		r := make([]byte, 6)
		_, _ = rand.Read(r)
		cfg.ClientID = "sonytest-" + hex.EncodeToString(r)
		saveCfg()
	}
}

// noSave stops the config (and so the PIN) being written to disk; report mode sets it.
var noSave bool

func saveCfg() {
	if noSave {
		return
	}
	b, _ := json.MarshalIndent(cfg, "", "  ")
	if err := os.WriteFile(cfgPath(), b, 0o600); err != nil {
		fmt.Println("warning: could not save config:", err)
	}
}

// ---------- HTTP helpers ----------

func req(method, url string, hdr map[string]string, body []byte) (int, string, error) {
	var rd io.Reader = http.NoBody
	if body != nil {
		rd = bytes.NewReader(body)
	}
	r, err := http.NewRequest(method, url, rd)
	if err != nil {
		return 0, "", err
	}
	for k, v := range hdr {
		r.Header[k] = []string{v} // keep exact header casing (SOAPACTION)
	}
	resp, err := hc.Do(r)
	if err != nil {
		return 0, "", err
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	return resp.StatusCode, string(b), nil
}

func cersHeaders() map[string]string {
	h := map[string]string{
		"X-CERS-DEVICE-ID":   cfg.ClientID,
		"X-CERS-DEVICE-INFO": cfg.ClientID,
	}
	if cfg.PIN != "" {
		h["Authorization"] = "Basic " + base64.StdEncoding.EncodeToString([]byte(":"+cfg.PIN))
	}
	return h
}

func needHost() bool {
	if cfg.Host == "" {
		fmt.Println("no host set. use:  host <ip>   (or run: discover)")
		return false
	}
	return true
}

func cersGet(path string, auth bool) (int, string, error) {
	var h map[string]string
	if auth {
		h = cersHeaders()
	}
	return req("GET", fmt.Sprintf("http://%s:%d%s", cfg.Host, portCERS, path), h, nil)
}

func soap(port int, ctl, service, action, inner string, auth bool) (int, string, error) {
	env := `<?xml version="1.0" encoding="utf-8"?>` +
		`<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">` +
		`<s:Body>` + inner + `</s:Body></s:Envelope>`
	h := map[string]string{
		"Content-Type": `text/xml; charset="utf-8"`,
		"SOAPACTION":   `"` + service + `#` + action + `"`,
	}
	if auth {
		for k, v := range cersHeaders() {
			h[k] = v
		}
	}
	return req("POST", fmt.Sprintf("http://%s:%d%s", cfg.Host, port, ctl), h, []byte(env))
}

func pretty(x string) string {
	return strings.TrimSpace(strings.ReplaceAll(x, "><", ">\n<"))
}

func tagVal(body, tag string) string {
	m := regexp.MustCompile(`<` + tag + `[^>]*>([^<]*)</` + tag + `>`).FindStringSubmatch(body)
	if m == nil {
		return ""
	}
	return strings.TrimSpace(m[1])
}

func attr(tag, name string) string {
	m := regexp.MustCompile(`\s` + name + `="([^"]*)"`).FindStringSubmatch(tag)
	if m == nil {
		return ""
	}
	return m[1]
}

func show(code int, body string, err error) bool {
	if err != nil {
		fmt.Println("  error:", err)
		return false
	}
	fmt.Printf("  HTTP %d\n", code)
	if strings.TrimSpace(body) == "" {
		fmt.Println("  (empty body)")
	} else {
		for _, l := range strings.Split(pretty(body), "\n") {
			fmt.Println("  " + l)
		}
	}
	return code >= 200 && code < 300
}

// ---------- commands ----------

func cmdDiscover(_ []string) {
	conn, err := net.ListenPacket("udp4", ":0")
	if err != nil {
		fmt.Println("error:", err)
		return
	}
	defer conn.Close()
	dst, _ := net.ResolveUDPAddr("udp4", "239.255.255.250:1900")
	for _, st := range []string{ircSvc, "upnp:rootdevice"} {
		msg := "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\nST: " + st + "\r\n\r\n"
		_, _ = conn.WriteTo([]byte(msg), dst)
	}
	fmt.Println("listening for SSDP replies (4s)...")
	seen := map[string]bool{}
	_ = conn.SetReadDeadline(time.Now().Add(4 * time.Second))
	buf := make([]byte, 4096)
	for {
		n, addr, err := conn.ReadFrom(buf)
		if err != nil {
			break
		}
		ip := addr.(*net.UDPAddr).IP.String()
		txt := string(buf[:n])
		low := strings.ToLower(txt)
		sony := strings.Contains(low, "sony") || strings.Contains(low, "ircc") || strings.Contains(low, ":50001") || strings.Contains(low, ":52323")
		if seen[ip] && !sony {
			continue
		}
		if seen[ip] {
			continue
		}
		seen[ip] = true
		loc := ""
		for _, l := range strings.Split(txt, "\r\n") {
			if strings.HasPrefix(strings.ToLower(l), "location:") {
				loc = strings.TrimSpace(l[9:])
			}
		}
		tag := ""
		if sony {
			tag = "   <-- looks like Sony"
		}
		fmt.Printf("  %s  %s%s\n", ip, loc, tag)
	}
	if len(seen) == 0 {
		fmt.Println("  nothing answered. Player may be fully off, or SSDP is blocked. Use: host <ip>")
	} else {
		fmt.Println("set one with:  host <ip>")
	}
}

func cmdHost(a []string) {
	if len(a) < 1 {
		fmt.Println("host =", cfg.Host)
		return
	}
	cfg.Host = a[0]
	saveCfg()
	fmt.Println("host set to", cfg.Host)
}

func cmdConfig(_ []string) {
	pin := "(none)"
	if cfg.PIN != "" {
		pin = "(set)"
	}
	fmt.Printf("host:      %s\nclient id: %s\nname:      %s\npin:       %s\nmac:       %s\nfile:      %s\n",
		cfg.Host, cfg.ClientID, cfg.Name, pin, cfg.MAC, cfgPath())
}

func cmdInfo(_ []string) {
	if !needHost() {
		return
	}
	code, body, err := cersGet("/getSystemInformation", false)
	if show(code, body, err) {
		if m := regexp.MustCompile(`field="MAC"\s+value="([0-9a-fA-F:-]+)"`).FindStringSubmatch(body); m != nil {
			cfg.MAC = m[1]
			saveCfg()
			fmt.Println("  (saved WOL MAC:", cfg.MAC+")")
		}
	}
}

func cmdPair(a []string) {
	if !needHost() {
		return
	}
	if len(a) == 0 {
		cfg.PIN = ""
		u := fmt.Sprintf("/register?name=%s&registrationType=initial&deviceId=%s&wolSupport=true", cfg.Name, cfg.ClientID)
		code, body, err := cersGet(u, true)
		if err != nil {
			fmt.Println("  error:", err)
			return
		}
		switch code {
		case 401:
			fmt.Println("  401 - good. The player should now be showing a PIN on screen (over HDMI).")
			fmt.Println("  Then run:  pair <pin>")
		case 200:
			fmt.Println("  200 - already registered with this client id?")
		default:
			show(code, body, nil)
		}
		return
	}
	cfg.PIN = a[0]
	u := fmt.Sprintf("/register?name=%s&registrationType=initial&deviceId=%s&wolSupport=true", cfg.Name, cfg.ClientID)
	code, body, err := cersGet(u, true)
	if err != nil {
		fmt.Println("  error:", err)
		return
	}
	if code == 200 {
		saveCfg()
		fmt.Println("  200 - paired. PIN saved to", configFn)
	} else {
		cfg.PIN = ""
		fmt.Printf("  paired FAILED (HTTP %d)\n", code)
		show(code, body, nil)
	}
}

func cmdUnpair(_ []string) {
	cfg.PIN = ""
	saveCfg()
	fmt.Println("local PIN cleared (player-side registration is untouched)")
}

func cmdStatus(_ []string) {
	if !needHost() {
		return
	}
	fmt.Println("== CERS getStatus")
	code, body, err := cersGet("/getStatus", true)
	show(code, body, err)
	if err == nil && code == 200 {
		fmt.Printf("  -> viewing entry: %v | disc entry: %v\n",
			strings.Contains(body, `name="viewing"`), strings.Contains(body, `name="disc"`))
	}
}

func cmdContent(_ []string) {
	if !needHost() {
		return
	}
	fmt.Println("== CERS getContentInformation")
	show(cersGet("/getContentInformation", true))
}

func cmdDial(_ []string) {
	if !needHost() {
		return
	}
	fmt.Println("== DIAL", videoApp)
	code, body, err := req("GET", fmt.Sprintf("http://%s:%d/apps/%s", cfg.Host, portDIAL, videoApp), nil, nil)
	if show(code, body, err) {
		fmt.Println("  -> state:", tagVal(body, "state"))
	}
}

func cmdAVT(_ []string) {
	if !needHost() {
		return
	}
	fmt.Println("== AVTransport GetTransportInfo (expected to stay NO_MEDIA_PRESENT for disc playback)")
	inner := `<u:GetTransportInfo xmlns:u="` + avtSvc + `"><InstanceID>0</InstanceID></u:GetTransportInfo>`
	code, body, err := soap(portDMR, "/upnp/control/AVTransport", avtSvc, "GetTransportInfo", inner, false)
	if err != nil {
		fmt.Println("  error:", err)
		return
	}
	fmt.Printf("  HTTP %d  state: %s\n", code, tagVal(body, "CurrentTransportState"))
}

func cmdIRCCStatus(_ []string) {
	if !needHost() {
		return
	}
	fmt.Println("== IRCC X_GetStatus (notes say: echo of last IRCC command, not playback state)")
	inner := `<u:X_GetStatus xmlns:u="` + ircSvc + `"><CategoryCode>AAMAABxa</CategoryCode></u:X_GetStatus>`
	code, body, err := soap(portIRCC, "/upnp/control/IRCC", ircSvc, "X_GetStatus", inner, false)
	if err != nil {
		fmt.Println("  error:", err)
		return
	}
	info := tagVal(body, "CurrentCommandInfo")
	raw, _ := base64.StdEncoding.DecodeString(info)
	fmt.Printf("  HTTP %d  CurrentStatus=%s  CurrentCommandInfo=%s  hex=%s\n",
		code, tagVal(body, "CurrentStatus"), info, hex.EncodeToString(raw))
}

func cmdProbe(a []string) {
	fmt.Printf("##### probe %s  host=%s\n", time.Now().Format(time.RFC3339), cfg.Host)
	cmdInfo(a)
	cmdStatus(a)
	cmdContent(a)
	cmdDial(a)
	cmdAVT(a)
	cmdIRCCStatus(a)
	fmt.Println("##### end probe (paste this back to share results)")
}

func sendCode(name string) bool {
	code := ""
	for k, v := range ircc {
		if strings.EqualFold(k, name) {
			code = v
			name = k
		}
	}
	if code == "" {
		if len(name) >= 12 {
			code = name // raw base64
			name = "(raw)"
		} else {
			fmt.Println("  unknown button:", name, " (try: buttons)")
			return false
		}
	}
	inner := `<u:X_SendIRCC xmlns:u="` + ircSvc + `"><IRCCCode>` + code + `</IRCCCode></u:X_SendIRCC>`
	st, body, err := soap(portIRCC, "/upnp/control/IRCC", ircSvc, "X_SendIRCC", inner, true)
	if err != nil {
		fmt.Println("  error:", err)
		return false
	}
	if st == 200 {
		fmt.Println("  sent", name, "- OK")
		return true
	}
	fmt.Printf("  sent %s - HTTP %d\n", name, st)
	if strings.TrimSpace(body) != "" {
		fmt.Println("  " + pretty(body))
	}
	return false
}

func cmdSend(a []string) {
	if !needHost() {
		return
	}
	if len(a) == 0 {
		fmt.Println("usage: send <Button> [Button ...]   e.g. send Play   |   send Down Down Confirm")
		return
	}
	for i, b := range a {
		sendCode(b)
		if i < len(a)-1 {
			time.Sleep(400 * time.Millisecond)
		}
	}
}

func cmdButtons(_ []string) {
	names := make([]string, 0, len(ircc))
	for k := range ircc {
		names = append(names, k)
	}
	sort.Strings(names)
	fmt.Println(strings.Join(names, ", "))
}

func cmdCmds(_ []string) {
	if !needHost() {
		return
	}
	fmt.Println("== CERS getRemoteCommandList (device's own table; needs pairing)")
	code, body, err := cersGet("/getRemoteCommandList", true)
	if err != nil || code != 200 {
		show(code, body, err)
		return
	}
	tags := regexp.MustCompile(`<command\b[^>]*>`).FindAllString(body, -1)
	fmt.Printf("  %d commands on device\n", len(tags))
	builtin := map[string]string{}
	for k, v := range ircc {
		builtin[strings.ToLower(k)] = v
	}
	var unknown []string
	for _, t := range tags {
		n, v := attr(t, "name"), attr(t, "value")
		if n == "" || v == "" {
			continue
		}
		mark := ""
		if _, ok := builtin[strings.ToLower(n)]; !ok {
			mark = "   (not in built-in table)"
			unknown = append(unknown, n)
		}
		fmt.Printf("  %-20s %s%s\n", n, v, mark)
	}
	if len(unknown) > 0 {
		fmt.Println("  Tip: you can send any of these by pasting its code:  send <base64>")
	}
}

func cmdApps(_ []string) {
	if !needHost() {
		return
	}
	fmt.Println("== DIAL appslist")
	code, body, err := req("GET", fmt.Sprintf("http://%s:%d/appslist", cfg.Host, portDIAL), nil, nil)
	if !show(code, body, err) {
		return
	}
	fmt.Println("  --- parsed")
	for _, blk := range regexp.MustCompile(`(?s)<app\b.*?</app>`).FindAllString(body, -1) {
		fmt.Printf("  %-40s %s\n", tagVal(blk, "id"), tagVal(blk, "name"))
	}
}

func cmdAppState(a []string) {
	if !needHost() || len(a) == 0 {
		fmt.Println("usage: appstate <app-id>   (see: apps)")
		return
	}
	code, body, err := req("GET", fmt.Sprintf("http://%s:%d/apps/%s", cfg.Host, portDIAL, a[0]), nil, nil)
	if show(code, body, err) {
		fmt.Println("  -> state:", tagVal(body, "state"))
	}
}

func cmdLaunch(a []string) {
	if !needHost() || len(a) == 0 {
		fmt.Println("usage: launch <app-id>   (see: apps)")
		return
	}
	fmt.Printf("DIAL launch of %s. The notes say this would restart an already-running app (e.g. the video player). Continue? [y/N] ", a[0])
	l, _ := stdin.ReadString('\n')
	if !strings.HasPrefix(strings.ToLower(strings.TrimSpace(l)), "y") {
		fmt.Println("cancelled")
		return
	}
	code, body, err := req("POST", fmt.Sprintf("http://%s:%d/apps/%s", cfg.Host, portDIAL, a[0]),
		map[string]string{"Content-Type": "text/plain"}, []byte{})
	show(code, body, err)
}

func cmdWake(a []string) {
	mac := cfg.MAC
	if len(a) > 0 {
		mac = a[0]
	}
	if mac == "" {
		fmt.Println("no MAC known. run `info` first (player must be on) or: wake <aa-bb-cc-dd-ee-ff>")
		return
	}
	hw, err := net.ParseMAC(strings.ReplaceAll(mac, "-", ":"))
	if err != nil {
		fmt.Println("bad MAC:", err)
		return
	}
	pkt := bytes.Repeat([]byte{0xff}, 6)
	for i := 0; i < 16; i++ {
		pkt = append(pkt, hw...)
	}
	sent := 0
	for _, port := range []int{9, 7} {
		c, err := net.Dial("udp4", "255.255.255.255:"+strconv.Itoa(port))
		if err != nil {
			fmt.Println("  error:", err)
			continue
		}
		_, _ = c.Write(pkt)
		c.Close()
		sent++
	}
	fmt.Printf("  magic packet sent to %s (%d broadcasts). If nothing happens, make sure this PC is on the player's LAN.\n", mac, sent)
}

func cmdRaw(a []string) {
	if !needHost() || len(a) < 2 {
		fmt.Println("usage: raw <port> </path>    authenticated GET, e.g. raw 50002 /getText")
		return
	}
	p, err := strconv.Atoi(a[0])
	if err != nil {
		fmt.Println("bad port")
		return
	}
	code, body, err := req("GET", fmt.Sprintf("http://%s:%d%s", cfg.Host, p, a[1]), cersHeaders(), nil)
	show(code, body, err)
}

func cmdSnapshot(_ []string) {
	if !needHost() {
		return
	}
	code, body, err := cersGet("/getSystemInformation", false)
	if err != nil || code != 200 {
		show(code, body, err)
		return
	}
	stamp := time.Now().Format("20060102-150405")
	fn := filepath.Join(baseDir(), "sysinfo-"+stamp+".xml")
	_ = os.WriteFile(fn, []byte(body), 0o644)
	last := filepath.Join(baseDir(), lastSysFn)
	prev, err := os.ReadFile(last)
	if err == nil {
		if string(prev) == body {
			fmt.Println("  identical to the last snapshot - no firmware/system change detected")
		} else {
			fmt.Println("  CHANGED since last snapshot:")
			pset := map[string]bool{}
			for _, l := range strings.Split(pretty(string(prev)), "\n") {
				pset[l] = true
			}
			nset := map[string]bool{}
			for _, l := range strings.Split(pretty(body), "\n") {
				nset[l] = true
				if !pset[l] {
					fmt.Println("   + " + l)
				}
			}
			for l := range pset {
				if !nset[l] {
					fmt.Println("   - " + l)
				}
			}
		}
	} else {
		fmt.Println("  first snapshot saved")
	}
	_ = os.WriteFile(last, []byte(body), 0o644)
	fmt.Println("  saved", fn)
}

type snap struct {
	online, viewing, disc bool
	dial, avt, ports      string
}

func takeSnap() snap {
	var s snap
	s.ports = portSummary()
	code, body, err := cersGet("/getStatus", true)
	if err == nil {
		s.online = true
		if code == 200 {
			s.viewing = strings.Contains(body, `name="viewing"`)
			s.disc = strings.Contains(body, `name="disc"`)
		}
	}
	c, b, e := req("GET", fmt.Sprintf("http://%s:%d/apps/%s", cfg.Host, portDIAL, videoApp), nil, nil)
	if e != nil || c != 200 {
		s.dial = "err"
	} else {
		s.dial = tagVal(b, "state")
	}
	inner := `<u:GetTransportInfo xmlns:u="` + avtSvc + `"><InstanceID>0</InstanceID></u:GetTransportInfo>`
	c, b, e = soap(portDMR, "/upnp/control/AVTransport", avtSvc, "GetTransportInfo", inner, false)
	if e != nil || c != 200 {
		s.avt = "err"
	} else {
		s.avt = tagVal(b, "CurrentTransportState")
	}
	return s
}

func cmdWatch(a []string) {
	if !needHost() {
		return
	}
	every := 3
	if len(a) > 0 {
		if n, err := strconv.Atoi(a[0]); err == nil && n > 0 {
			every = n
		}
	}
	fmt.Printf("watching every %ds; press Enter to stop. Changes are also logged to %s\n", every, watchLog)
	fmt.Println("columns: online | CERS viewing | disc entry | DIAL videoplayer | AVTransport | TCP port states")
	oldTO := hc.Timeout
	hc.Timeout = 2 * time.Second
	defer func() { hc.Timeout = oldTO }()
	stop := make(chan struct{})
	go func() { _, _ = stdin.ReadString('\n'); close(stop) }()
	lf, _ := os.OpenFile(filepath.Join(baseDir(), watchLog), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if lf != nil {
		defer lf.Close()
	}
	var prev *snap
	t := time.NewTicker(time.Duration(every) * time.Second)
	defer t.Stop()
	for {
		s := takeSnap()
		if prev == nil || s != *prev {
			line := fmt.Sprintf("%s  online=%v  viewing=%v  disc=%v  dial=%s  avt=%s  ports=[%s]",
				time.Now().Format("15:04:05"), s.online, s.viewing, s.disc, s.dial, s.avt, s.ports)
			fmt.Println(line)
			if lf != nil {
				_, _ = lf.WriteString(time.Now().Format(time.RFC3339) + " " + line + "\n")
			}
			cp := s
			prev = &cp
		}
		select {
		case <-stop:
			fmt.Println("stopped")
			return
		case <-t.C:
		}
	}
}

func localIP() string {
	c, err := net.Dial("udp4", cfg.Host+":1")
	if err != nil {
		return ""
	}
	defer c.Close()
	return c.LocalAddr().(*net.UDPAddr).IP.String()
}

// cmdSubscribe does a UPnP GENA SUBSCRIBE and prints whatever the player pushes.
func cmdSubscribe(a []string) {
	if !needHost() {
		return
	}
	if len(a) < 2 {
		fmt.Println("usage: subscribe <port> </event/path>")
		fmt.Println("  e.g. subscribe 52323 /upnp/event/AVTransport")
		fmt.Println("       subscribe 52323 /upnp/event/RenderingControl")
		return
	}
	ip := localIP()
	if ip == "" {
		fmt.Println("could not work out this PC's LAN address")
		return
	}
	ln, err := net.Listen("tcp4", ":0")
	if err != nil {
		fmt.Println("error:", err)
		return
	}
	cbPort := ln.Addr().(*net.TCPAddr).Port
	lf, _ := os.OpenFile(filepath.Join(baseDir(), "sony-bdp-events.log"), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if lf != nil {
		defer lf.Close()
	}
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(io.LimitReader(r.Body, 1<<20))
		txt := pretty(html.UnescapeString(string(b)))
		stamp := time.Now().Format("15:04:05")
		fmt.Printf("\n[%s] %s seq=%s\n", stamp, r.Method, r.Header.Get("SEQ"))
		for _, l := range strings.Split(txt, "\n") {
			fmt.Println("  " + l)
		}
		if lf != nil {
			_, _ = lf.WriteString("[" + time.Now().Format(time.RFC3339) + "] " + r.Method + " seq=" + r.Header.Get("SEQ") + "\n" + txt + "\n\n")
		}
		w.WriteHeader(200)
	})}
	go func() { _ = srv.Serve(ln) }()
	defer srv.Close()

	url := fmt.Sprintf("http://%s:%s%s", cfg.Host, a[0], a[1])
	r, _ := http.NewRequest("SUBSCRIBE", url, http.NoBody)
	r.Header["CALLBACK"] = []string{fmt.Sprintf("<http://%s:%d/>", ip, cbPort)}
	r.Header["NT"] = []string{"upnp:event"}
	r.Header["TIMEOUT"] = []string{"Second-600"}
	resp, err := hc.Do(r)
	if err != nil {
		fmt.Println("  error:", err)
		return
	}
	b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<16))
	resp.Body.Close()
	fmt.Printf("  HTTP %d  SID=%s  TIMEOUT=%s\n", resp.StatusCode, resp.Header.Get("SID"), resp.Header.Get("TIMEOUT"))
	if resp.StatusCode != 200 {
		if len(b) > 0 {
			fmt.Println("  " + pretty(string(b)))
		}
		return
	}
	sid := resp.Header.Get("SID")
	fmt.Printf("listening on %s:%d for events (auto-renews). Play/pause/stop something now and note the clock times. Press Enter to stop.\n", ip, cbPort)
	fmt.Println("(if nothing ever arrives, Windows Firewall may be blocking inbound - allow sonytool on private networks)")
	done := make(chan struct{})
	go func() { _, _ = stdin.ReadString('\n'); close(done) }()
	renew := time.NewTicker(100 * time.Second)
	defer renew.Stop()
loop:
	for {
		select {
		case <-done:
			break loop
		case <-renew.C:
			rq, _ := http.NewRequest("SUBSCRIBE", url, http.NoBody)
			rq.Header["SID"] = []string{sid}
			rq.Header["TIMEOUT"] = []string{"Second-300"}
			if rr, err := hc.Do(rq); err == nil {
				rr.Body.Close()
				fmt.Printf("(renewed subscription, HTTP %d)\n", rr.StatusCode)
			} else {
				fmt.Println("(renew failed:", err, ")")
			}
		}
	}
	u, _ := http.NewRequest("UNSUBSCRIBE", url, http.NoBody)
	u.Header["SID"] = []string{sid}
	if rr, err := hc.Do(u); err == nil {
		rr.Body.Close()
		fmt.Println("unsubscribed (HTTP", rr.StatusCode, ")")
	}
}

// cmdStop closes a DIAL app via DELETE (the player reported allowStop="true").
func cmdStop(a []string) {
	if !needHost() || len(a) == 0 {
		fmt.Println("usage: stop <app-id>   (see: apps)")
		return
	}
	fmt.Printf("DIAL stop of %s. If a disc is playing and this is the video player, playback will end. Continue? [y/N] ", a[0])
	l, _ := stdin.ReadString('\n')
	if !strings.HasPrefix(strings.ToLower(strings.TrimSpace(l)), "y") {
		fmt.Println("cancelled")
		return
	}
	base := fmt.Sprintf("http://%s:%d/apps/%s", cfg.Host, portDIAL, a[0])
	code, body, err := req("GET", base, nil, nil)
	if err != nil {
		fmt.Println("  error:", err)
		return
	}
	href := "run"
	if m := regexp.MustCompile(`<link[^>]*\shref="([^"]*)"`).FindStringSubmatch(body); m != nil && m[1] != "" {
		href = m[1]
	}
	target := base + "/" + strings.TrimPrefix(href, "/")
	if strings.HasPrefix(href, "http") {
		target = href
	}
	fmt.Printf("  state was HTTP %d / %q; DELETE %s\n", code, tagVal(body, "state"), target)
	show(req("DELETE", target, nil, nil))
}

// cmdTCP pokes a raw TCP port: connect, optionally send text, print what comes back.
func cmdTCP(a []string) {
	if !needHost() || len(a) == 0 {
		fmt.Println("usage: tcp <port> [text to send]   e.g. tcp 50004")
		return
	}
	conn, err := net.DialTimeout("tcp", cfg.Host+":"+a[0], 3*time.Second)
	if err != nil {
		fmt.Println("  error:", err)
		return
	}
	defer conn.Close()
	fmt.Println("  connected")
	if len(a) > 1 {
		_, _ = conn.Write([]byte(strings.Join(a[1:], " ") + "\r\n"))
	}
	_ = conn.SetReadDeadline(time.Now().Add(3 * time.Second))
	buf := make([]byte, 2048)
	n, err := conn.Read(buf)
	if n > 0 {
		fmt.Printf("  got %d bytes: %q\n  hex: %s\n", n, buf[:n], hex.EncodeToString(buf[:n]))
	} else {
		fmt.Println("  no banner within 3s (", err, ")")
	}
}

// cmdPaths tries common HTTP paths on one port, slowly, and prints status and size.
func cmdPaths(a []string) {
	if !needHost() || len(a) == 0 {
		fmt.Println("usage: paths <port>   e.g. paths 50201")
		return
	}
	list := []string{
		"/", "/dd.xml", "/dial.xml", "/dial/dd.xml", "/description.xml", "/desc.xml", "/device.xml",
		"/ssdp/device-desc.xml", "/upnp/desc.xml", "/Ircc.xml", "/dmr.xml", "/appslist", "/apps",
		"/getSystemInformation", "/getStatus", "/getRemoteCommandList", "/actionList", "/sony/system",
		"/sony/guide", "/sony/avContent", "/sony/audio", "/api", "/status", "/info", "/version",
		"/notification", "/event", "/events", "/ws", "/index.html",
	}
	fmt.Printf("GET %d paths on port %s (about %d s)\n", len(list), a[0], len(list)/3+1)
	for _, p := range list {
		code, body, err := req("GET", fmt.Sprintf("http://%s:%s%s", cfg.Host, a[0], p), nil, nil)
		switch {
		case err != nil:
			fmt.Printf("  %-26s error: %v\n", p, err)
		case code == 404:
			fmt.Printf("  %-26s 404\n", p)
		default:
			first := strings.TrimSpace(strings.SplitN(body, "\n", 2)[0])
			if len(first) > 70 {
				first = first[:70]
			}
			fmt.Printf("  %-26s HTTP %d  %d bytes  %s\n", p, code, len(body), first)
		}
		time.Sleep(350 * time.Millisecond)
	}
	fmt.Println("done. Anything that is not 404 is worth a closer look.")
}

type portItem struct {
	name string
	port int
}

var watchPorts = []portItem{{"IRCC", portIRCC}, {"CERS", portCERS}, {"DIAL", portDIAL}, {"DMR", portDMR}}
var allPorts = []portItem{{"IRCC", portIRCC}, {"CERS", portCERS}, {"?", 50201}, {"DIAL", portDIAL}, {"DMR", portDMR}, {"RDIS", 50004}}

// portState: open = service up; refused = host alive but service down; timeout = no answer at all.
func portState(port int) string {
	c, err := net.DialTimeout("tcp", fmt.Sprintf("%s:%d", cfg.Host, port), 1500*time.Millisecond)
	if err == nil {
		c.Close()
		return "open"
	}
	if strings.Contains(strings.ToLower(err.Error()), "refused") {
		return "refused"
	}
	return "timeout"
}

func scanPorts(items []portItem) []string {
	out := make([]string, len(items))
	done := make(chan struct{}, len(items))
	for i, it := range items {
		go func(i, p int) {
			out[i] = portState(p)
			done <- struct{}{}
		}(i, it.port)
	}
	for range items {
		<-done
	}
	return out
}

func portSummary() string {
	st := scanPorts(watchPorts)
	parts := make([]string, len(st))
	for i, s := range st {
		parts[i] = watchPorts[i].name + ":" + s
	}
	return strings.Join(parts, " ")
}

func cmdPorts(_ []string) {
	if !needHost() {
		return
	}
	st := scanPorts(allPorts)
	fmt.Println("TCP port states (open = up; refused = host alive, service down; timeout = no answer):")
	for i, it := range allPorts {
		fmt.Printf("  %-6s %-6d %s\n", it.name, it.port, st[i])
	}
}

// cmdLite is a gentle poller: every N seconds (default 10, min 5) it does 2 TCP connects
// and at most 2 HTTP requests, and prints only when something changes.
func cmdLite(a []string) {
	if !needHost() {
		return
	}
	every := 10
	if len(a) > 0 {
		if n, err := strconv.Atoi(a[0]); err == nil && n >= 5 {
			every = n
		}
	}
	fmt.Printf("lite watch every %ds (2 TCP checks + up to 2 requests per cycle). Press Enter to stop. Logged to %s\n", every, watchLog)
	oldTO := hc.Timeout
	hc.Timeout = 3 * time.Second
	defer func() { hc.Timeout = oldTO }()
	stop := make(chan struct{})
	go func() { _, _ = stdin.ReadString('\n'); close(stop) }()
	lf, _ := os.OpenFile(filepath.Join(baseDir(), watchLog), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if lf != nil {
		defer lf.Close()
	}
	t := time.NewTicker(time.Duration(every) * time.Second)
	defer t.Stop()
	prev := ""
	for {
		cers := portState(portCERS)
		dial := portState(portDIAL)
		extra := ""
		if cers == "open" {
			code, body, err := cersGet("/getStatus", true)
			switch {
			case err != nil:
				extra += " status=err"
			case code != 200:
				extra += fmt.Sprintf(" status=HTTP%d", code)
			default:
				extra += fmt.Sprintf(" viewing=%v disc=%v", strings.Contains(body, `name="viewing"`), strings.Contains(body, `name="disc"`))
			}
		}
		if dial == "open" {
			c, b, e := req("GET", fmt.Sprintf("http://%s:%d/apps/%s", cfg.Host, portDIAL, videoApp), nil, nil)
			if e != nil || c != 200 {
				extra += " dial=err"
			} else {
				extra += " dial=" + tagVal(b, "state")
			}
		}
		line := fmt.Sprintf("cers=%s dial=%s%s", cers, dial, extra)
		if line != prev {
			out := time.Now().Format("15:04:05") + "  " + line
			fmt.Println(out)
			if lf != nil {
				_, _ = lf.WriteString(time.Now().Format(time.RFC3339) + " lite " + line + "\n")
			}
			prev = line
		}
		select {
		case <-stop:
			fmt.Println("stopped")
			return
		case <-t.C:
		}
	}
}

// ---------- shell ----------

const help = `Commands
  discover                 find players on the LAN via SSDP
  host <ip>                set the player's IP        config   show saved settings
  info                     system info (no pairing needed); saves WOL MAC
  pair                     start pairing (player shows a PIN over HDMI)
  pair <pin>               finish pairing
  unpair                   forget the saved PIN locally
  status                   CERS getStatus (+ whether 'viewing' / 'disc' present)
  content                  CERS getContentInformation
  dial                     DIAL state of the video player app
  avt                      AVTransport state          ircc-status   IRCC X_GetStatus
  probe                    run all of the above in one go (paste this back to me)
  watch [secs]             poll all signals, print changes (Enter to stop)
  snapshot                 save getSystemInformation and diff vs last (firmware change check)
  send <Button...>         send remote buttons, e.g.  send Play  |  send Down Down Confirm
  buttons                  list built-in button names
  cmds                     fetch the device's own command table (needs pairing)
  apps                     list DIAL apps             appstate <id>   DIAL state of one app
  launch <id>              DIAL launch an app (asks first)
  lite [secs]              GENTLE poller (default 10s): port + status changes only. Prefer this to watch.
  ports                    TCP open/refused/timeout for every known port (power-state check)
  stop <id>                DIAL stop an app (asks first)
  subscribe <port> <path>  UPnP event subscription, prints pushed events (Enter to stop)
  notify                   guided test of the player's "Notification" feature (events, getStatus variants);
                           needs pairing, you press a few buttons on the remote, saves a file to Downloads
  playback                 guided test: full getStatus during playback, history list classes, native text box,
                           read-only info pages; needs pairing, saves a file to Downloads
  extras                   guided test: read-only information pages, then typing text into on-screen keyboards;
                           needs pairing, saves a file to Downloads
  deeplink                 guided test: does the app launcher accept a payload that opens one specific
                           YouTube video / Netflix title? needs no pairing, saves a file to Downloads
  whichapp                 guided test: does the player name the app that is open? needs pairing, saves a file
  tray                     guided test: can the tray position (open / closed) be read? presses Eject for you,
                           needs pairing, saves a file to Downloads
  oldplayer                guided check for older players (e.g. BDP-S470) that answer 403 to everything: tries other
                           names and addresses, with the registration screen open too, and a button without pairing
  dlna                     read-only look at the network-playback side, plus an optional test video; saves a file
  tcp <port> [text]        raw TCP poke, e.g. tcp 50004
  paths <port>             gently GET a list of common paths on a port, one at a time
  rawhttp <port>           send ~10 differently shaped HTTP-like requests to a port and print the full replies
  report                   run EVERY test automatically and save a report to Downloads (also what happens
                           when the program is started with no arguments, e.g. by double-clicking it)
  wake [mac]               Wake-on-LAN magic packet
  raw <port> </path>       authenticated GET, for poking at untried endpoints
  help, quit`

func dispatch(cmd string, a []string) bool {
	switch strings.ToLower(cmd) {
	case "discover":
		cmdDiscover(a)
	case "host":
		cmdHost(a)
	case "config":
		cmdConfig(a)
	case "info":
		cmdInfo(a)
	case "pair":
		cmdPair(a)
	case "unpair":
		cmdUnpair(a)
	case "status":
		cmdStatus(a)
	case "content":
		cmdContent(a)
	case "dial":
		cmdDial(a)
	case "avt":
		cmdAVT(a)
	case "ircc-status":
		cmdIRCCStatus(a)
	case "probe":
		cmdProbe(a)
	case "watch":
		cmdWatch(a)
	case "snapshot":
		cmdSnapshot(a)
	case "send":
		cmdSend(a)
	case "buttons":
		cmdButtons(a)
	case "cmds":
		cmdCmds(a)
	case "apps":
		cmdApps(a)
	case "appstate":
		cmdAppState(a)
	case "launch":
		cmdLaunch(a)
	case "lite":
		cmdLite(a)
	case "ports":
		cmdPorts(a)
	case "stop":
		cmdStop(a)
	case "subscribe":
		cmdSubscribe(a)
	case "notify":
		cmdNotify(a)
	case "playback":
		cmdPlayback(a)
	case "extras":
		cmdExtras(a)
	case "deeplink":
		cmdDeeplink(a)
	case "whichapp":
		cmdWhichApp(a)
	case "dlna":
		cmdDlna(a)
	case "tray":
		cmdTray(a)
	case "oldplayer":
		cmdOldPlayer(a)
	case "tcp":
		cmdTCP(a)
	case "paths":
		cmdPaths(a)
	case "report":
		runReport()
	case "rawhttp":
		if !needHost() || len(a) == 0 {
			fmt.Println("usage: rawhttp <port>   e.g. rawhttp 54400")
			return true
		}
		p, _ := strconv.Atoi(a[0])
		rawHTTPMatrix(p)
	case "wake":
		cmdWake(a)
	case "raw":
		cmdRaw(a)
	case "help", "?":
		fmt.Println(help)
	case "quit", "exit":
		return false
	default:
		fmt.Println("unknown command:", cmd, " (try: help)")
	}
	return true
}

// defaultMode is what happens when the program is started with no arguments: "report" (the guided
// automatic test, for testers) or "shell" (the interactive prompt). Set at build time with
// -ldflags "-X main.defaultMode=shell" to make the manual build.
var defaultMode = "report"

func main() {
	if (len(os.Args) == 1 && defaultMode == "report") || (len(os.Args) > 1 && os.Args[1] == "report") {
		noSave = true // report mode never writes the PIN to disk
	}
	loadCfg()
	if len(os.Args) > 1 && os.Args[1] != "shell" {
		dispatch(os.Args[1], os.Args[2:])
		return
	}
	if len(os.Args) == 1 && defaultMode == "report" {
		runReport()
		return
	}
	fmt.Println("sonytool - Sony Blu-ray IP control test harness (interactive shell)")
	fmt.Println("host:", map[bool]string{true: cfg.Host, false: "(not set - run: discover, then: host <ip>)"}[cfg.Host != ""])
	fmt.Println("type 'help' for commands")
	for {
		fmt.Print("sony> ")
		line, err := stdin.ReadString('\n')
		line = strings.TrimSpace(line)
		if line != "" {
			f := strings.Fields(line)
			if !dispatch(f[0], f[1:]) {
				return
			}
		}
		if err != nil {
			return
		}
	}
}
