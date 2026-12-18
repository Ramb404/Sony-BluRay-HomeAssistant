package main

// report.go - the "full report" mode. Running sonytool with no arguments (for example by
// double-clicking the exe) walks through every test we need to add support for a new player
// model, asks a few simple questions, and saves everything it saw to a text file in the
// Downloads folder. Send that file back.
//
// Nothing here is destructive: it reads state, presses harmless remote buttons (only if you
// agree), and never sends Power, Eject or Confirm. It does not store the PIN on disk.

import (
	"bytes"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const toolVersion = "18 (full report)"

// hc3 is a quicker client for probing ports that may not speak HTTP at all.
var hc3 = &http.Client{Timeout: 3 * time.Second}

// ---------------------------------------------------------------- small helpers

func ask(prompt, def string) string {
	fmt.Print(prompt)
	time.Sleep(30 * time.Millisecond)
	l, _ := stdin.ReadString('\n')
	l = strings.TrimSpace(l)
	if l == "" {
		return def
	}
	return l
}

func askYN(prompt string, def bool) bool {
	hint := " [Y/n] "
	if !def {
		hint = " [y/N] "
	}
	a := strings.ToLower(ask(prompt+hint, ""))
	if a == "" {
		return def
	}
	return strings.HasPrefix(a, "y")
}

func pause(msg string) {
	fmt.Print(msg + " (press Enter) ")
	time.Sleep(30 * time.Millisecond)
	_, _ = stdin.ReadString('\n')
}

func section(title string) {
	fmt.Printf("\n==================== %s ====================  [%s]\n", title, time.Now().Format("15:04:05"))
	saveReport() // keep a partial copy on disk, in case the window is closed early
}

func step(name string, fn func()) {
	defer func() {
		if r := recover(); r != nil {
			fmt.Printf("  !! step %q crashed: %v (continuing)\n", name, r)
		}
	}()
	fn()
}

var (
	facts      []string
	repCap     capture
	reportPath string
)

// saveReport writes everything captured so far (masked) to the report file.
func saveReport() {
	if reportPath == "" {
		return
	}
	time.Sleep(50 * time.Millisecond) // let the output pipe drain
	repCap.mu.Lock()
	text := repCap.buf.String()
	repCap.mu.Unlock()
	out := mask(strings.ReplaceAll(text, "\r\n", "\n"))
	out = strings.ReplaceAll(out, "\n", "\r\n")
	if err := os.WriteFile(reportPath, []byte(out), 0o644); err != nil {
		alt := filepath.Join(baseDir(), filepath.Base(reportPath))
		if os.WriteFile(alt, []byte(out), 0o644) == nil {
			reportPath = alt
		}
	}
}

func fact(format string, a ...any) { facts = append(facts, fmt.Sprintf(format, a...)) }

func compact(s string) string {
	return strings.Join(strings.Fields(s), " ")
}

func clip(s string, n int) string {
	s = compact(s)
	if len(s) > n {
		return s[:n] + "..."
	}
	return s
}

func hostPort(p int) string { return net.JoinHostPort(cfg.Host, strconv.Itoa(p)) }

// httpProbe does one request and returns status, headers (as text) and body.
func httpProbe(method string, port int, path string, body string, hdr map[string]string) (int, string, string, error) {
	var rd io.Reader = http.NoBody
	if body != "" {
		rd = strings.NewReader(body)
	}
	r, err := http.NewRequest(method, "http://"+hostPort(port)+path, rd)
	if err != nil {
		return 0, "", "", err
	}
	for k, v := range hdr {
		r.Header[k] = []string{v}
	}
	resp, err := hc3.Do(r)
	if err != nil {
		return 0, "", "", err
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	var hs []string
	for k, v := range resp.Header {
		hs = append(hs, k+": "+strings.Join(v, ","))
	}
	sort.Strings(hs)
	return resp.StatusCode, strings.Join(hs, " | "), string(b), nil
}

// ---------------------------------------------------------------- output capture + masking

type capture struct {
	mu  sync.Mutex
	buf bytes.Buffer
}

func (c *capture) Write(p []byte) (int, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.buf.Write(p)
}

var (
	macColon = regexp.MustCompile(`(?i)\b([0-9a-f]{2}:[0-9a-f]{2}:[0-9a-f]{2}):[0-9a-f]{2}:[0-9a-f]{2}:[0-9a-f]{2}\b`)
	macDash  = regexp.MustCompile(`(?i)\b([0-9a-f]{2}-[0-9a-f]{2}-[0-9a-f]{2})-[0-9a-f]{2}-[0-9a-f]{2}-[0-9a-f]{2}\b`)
	uuidTail = regexp.MustCompile(`(?i)(uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{6})[0-9a-f]{6}`)
)

// mask hides the device-specific half of MAC addresses (and of UUIDs that embed one).
// The first three bytes (the manufacturer) are kept.
func mask(s string) string {
	s = macColon.ReplaceAllString(s, "${1}:xx:xx:xx")
	s = macDash.ReplaceAllString(s, "${1}-xx-xx-xx")
	s = uuidTail.ReplaceAllString(s, "${1}xxxxxx")
	return s
}

func downloadsDir() string {
	if h, err := os.UserHomeDir(); err == nil {
		d := filepath.Join(h, "Downloads")
		if st, err := os.Stat(d); err == nil && st.IsDir() {
			return d
		}
	}
	return baseDir()
}

// ---------------------------------------------------------------- SSDP

type ssdpHit struct{ ip, st, usn, loc, server string }

func ssdpSearch(sts []string, wait time.Duration) []ssdpHit {
	conn, err := net.ListenPacket("udp4", ":0")
	if err != nil {
		fmt.Println("  SSDP error:", err)
		return nil
	}
	defer conn.Close()
	dst, _ := net.ResolveUDPAddr("udp4", "239.255.255.250:1900")
	for _, st := range sts {
		msg := "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\nST: " + st + "\r\n\r\n"
		_, _ = conn.WriteTo([]byte(msg), dst)
		time.Sleep(100 * time.Millisecond)
	}
	var hits []ssdpHit
	seen := map[string]bool{}
	_ = conn.SetReadDeadline(time.Now().Add(wait))
	buf := make([]byte, 8192)
	for {
		n, addr, err := conn.ReadFrom(buf)
		if err != nil {
			break
		}
		h := ssdpHit{ip: addr.(*net.UDPAddr).IP.String()}
		for _, l := range strings.Split(string(buf[:n]), "\r\n") {
			low := strings.ToLower(l)
			switch {
			case strings.HasPrefix(low, "st:"):
				h.st = strings.TrimSpace(l[3:])
			case strings.HasPrefix(low, "usn:"):
				h.usn = strings.TrimSpace(l[4:])
			case strings.HasPrefix(low, "location:"):
				h.loc = strings.TrimSpace(l[9:])
			case strings.HasPrefix(low, "server:"):
				h.server = strings.TrimSpace(l[7:])
			}
		}
		key := h.ip + h.st + h.usn
		if !seen[key] {
			seen[key] = true
			hits = append(hits, h)
		}
	}
	return hits
}

func looksSony(h ssdpHit) bool {
	t := strings.ToLower(h.st + h.usn + h.loc + h.server)
	for _, k := range []string{"sony", "ircc", ":50001", ":52323", ":50202", ":50201", "bdp_dial"} {
		if strings.Contains(t, k) {
			return true
		}
	}
	return false
}

var ssdpTargets = []string{
	ircSvc,
	"urn:dial-multiscreen-org:service:dial:1",
	"urn:schemas-upnp-org:device:MediaRenderer:1",
	"upnp:rootdevice",
	"ssdp:all",
}

func chooseHost(hits []ssdpHit) string {
	cands := map[string]bool{}
	for _, h := range hits {
		if looksSony(h) {
			cands[h.ip] = true
		}
	}
	var ips []string
	for ip := range cands {
		ips = append(ips, ip)
	}
	sort.Strings(ips)
	switch len(ips) {
	case 0:
		fmt.Println("No Sony player was found automatically (it may be off, or this PC may be on a different network).")
	case 1:
		if askYN("Found a Sony device at "+ips[0]+". Use it?", true) {
			return ips[0]
		}
	default:
		fmt.Println("Found several Sony devices:")
		for i, ip := range ips {
			fmt.Printf("  %d) %s\n", i+1, ip)
		}
		a := ask("Type the number to use, or type an IP address: ", "1")
		if n, err := strconv.Atoi(a); err == nil && n >= 1 && n <= len(ips) {
			return ips[n-1]
		}
		if net.ParseIP(a) != nil {
			return a
		}
	}
	def := cfg.Host
	for {
		a := ask("Type the player's IP address (shown in the player's network settings) "+
			map[bool]string{true: "[" + def + "]", false: ""}[def != ""]+": ", def)
		if net.ParseIP(a) != nil {
			return a
		}
		fmt.Println("That is not a valid IP address, try again (example 192.168.1.50).")
	}
}

// ---------------------------------------------------------------- ports

type portSpec struct {
	port int
	note string
}

func scanSpecs() []portSpec {
	known := map[int]string{
		80: "web", 443: "web (TLS)", 2869: "UPnP", 5000: "web", 8008: "web", 8060: "web", 8080: "web",
		8443: "web (TLS)", 9000: "web", 10000: "JSON API on newer models (UBP-X800 per another project)",
		50001: "IRCC (remote buttons)", 50002: "CERS (pairing, status)", 50004: "RDIS (seen on UBP-X700)",
		50201: "DIAL device description", 50202: "DIAL (apps)", 52323: "DLNA / UPnP renderer",
		54400: "unidentified, open on some players (found by nmap)",
	}
	set := map[int]bool{}
	for p := range known {
		set[p] = true
	}
	for p := 10001; p <= 10003; p++ {
		set[p] = true
	}
	for p := 50000; p <= 50010; p++ {
		set[p] = true
	}
	for p := 50200; p <= 50210; p++ {
		set[p] = true
	}
	for p := 52322; p <= 52325; p++ {
		set[p] = true
	}
	for p := 54399; p <= 54402; p++ {
		set[p] = true
	}
	for p := 49152; p <= 49154; p++ {
		set[p] = true
	}
	var out []portSpec
	for p := range set {
		out = append(out, portSpec{p, known[p]})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].port < out[j].port })
	return out
}

// scanLimited checks ports a few at a time so the player is never flooded.
func scanLimited(specs []portSpec) map[int]string {
	res := map[int]string{}
	var mu sync.Mutex
	sem := make(chan struct{}, 4)
	var wg sync.WaitGroup
	for _, s := range specs {
		wg.Add(1)
		sem <- struct{}{}
		go func(p int) {
			defer wg.Done()
			st := portState(p)
			mu.Lock()
			res[p] = st
			mu.Unlock()
			<-sem
		}(s.port)
		time.Sleep(40 * time.Millisecond)
	}
	wg.Wait()
	return res
}

var corePorts = []portSpec{{50001, "IRCC"}, {50002, "CERS"}, {50201, "DIAL desc"}, {50202, "DIAL"}, {52323, "DLNA"}, {10000, "JSON?"}}

func coreSummary() string {
	st := scanLimited(corePorts)
	var parts []string
	for _, s := range corePorts {
		parts = append(parts, fmt.Sprintf("%d:%s", s.port, st[s.port]))
	}
	return strings.Join(parts, " ")
}

type jsonProbe struct{ path, method, params string }

func rpc(service, method, params string) jsonProbe {
	return jsonProbe{"/sony/" + service, method, params}
}

// Every request here only reads. The method names follow Sony's JSON-RPC style (Bravia and
// Songpal devices) and are a guess for these players: "method not found" and errors are expected.
var jsonProbes = func() []jsonProbe {
	var p []jsonProbe
	services := []string{"guide", "system", "avContent", "audio", "appControl", "videoScreen", "accessControl"}
	for _, s := range services {
		p = append(p, rpc(s, "getVersions", "[]"), rpc(s, "getMethodTypes", `[""]`))
	}
	p = append(p, rpc("guide", "getSupportedApiInfo", `[{"services":["system","avContent","guide","audio","appControl","videoScreen","accessControl"]}]`))
	for _, s := range services {
		p = append(p, rpc(s, "getSupportedApiInfo", `[{"services":["`+s+`"]}]`))
	}
	p = append(p,
		rpc("system", "getSystemInformation", "[]"),
		rpc("system", "getPowerStatus", "[]"),
		rpc("system", "getInterfaceInformation", "[]"),
		rpc("system", "getSystemSupportedFunction", "[]"),
		rpc("system", "getRemoteControllerInfo", "[]"),
		rpc("system", "getNetworkSettings", `[{"netif":""}]`),
		rpc("system", "getWolMode", "[]"),
		rpc("system", "getPowerSettings", "[]"),
		rpc("system", "getCurrentTime", "[]"),
		rpc("avContent", "getPlayingContentInfo", "[]"),
		rpc("avContent", "getSchemeList", "[]"),
		rpc("avContent", "getSourceList", `[{"scheme":"storage"}]`),
		rpc("avContent", "getSourceList", `[{"scheme":"extInput"}]`),
		rpc("avContent", "getContentCount", `[{"source":"storage:","type":"","target":"all","view":"flat"}]`),
		rpc("avContent", "getContentList", `[{"uri":"storage:","stIdx":0,"cnt":5,"view":"flat","sort":""}]`),
		rpc("avContent", "getCurrentExternalInputsStatus", "[]"),
		rpc("appControl", "getApplicationList", "[]"),
		rpc("appControl", "getApplicationStatusList", "[]"),
		rpc("appControl", "getWebAppStatus", "[]"),
		rpc("audio", "getVolumeInformation", "[]"),
		rpc("audio", "getSoundSettings", `[{"target":""}]`),
	)
	return p
}()

func probeJSON(port int) {
	fmt.Printf("  -- read-only JSON requests on port %d (a guess at the API shape; errors are expected on players without it)\n", port)
	// A fragile network stack: go slowly, and stop after a run of failures to connect.
	failures := 0
	for _, p := range jsonProbes {
		body := fmt.Sprintf(`{"method":%q,"id":1,"params":%s,"version":"1.0"}`, p.method, p.params)
		code, _, resp, err := httpProbe("POST", port, p.path, body, map[string]string{"Content-Type": "application/json"})
		if err != nil {
			fmt.Printf("  POST %-20s %s -> error: %v\n", p.path, p.method, err)
			if failures++; failures >= 4 {
				fmt.Println("  four requests in a row failed, so the rest of the JSON requests are skipped")
				return
			}
		} else {
			failures = 0
			limit := 300
			if strings.HasPrefix(p.method, "get") && (strings.Contains(p.method, "Supported") || strings.Contains(p.method, "MethodTypes") || strings.Contains(p.method, "Versions") || strings.Contains(p.method, "List") || p.method == "getRemoteControllerInfo") {
				limit = 2500
			}
			fmt.Printf("  POST %-20s %s -> HTTP %d  %s\n", p.path, p.method, code, clip(resp, limit))
		}
		time.Sleep(400 * time.Millisecond)
	}
	// Plain GETs, to see whether anything answers without a request body.
	for _, path := range []string{"/", "/sony", "/sony/system", "/dd.xml", "/description.xml"} {
		code, _, resp, err := httpProbe("GET", port, path, "", nil)
		if err != nil {
			fmt.Printf("  GET  %-20s -> error: %v\n", path, err)
		} else {
			fmt.Printf("  GET  %-20s -> HTTP %d  %s\n", path, code, clip(resp, 300))
		}
		time.Sleep(400 * time.Millisecond)
	}
}

func describeOpen(port int) bool {
	code, hdrs, body, err := httpProbe("GET", port, "/", "", nil)
	if err == nil {
		fmt.Printf("  port %d: HTTP %d  headers: %s\n           body: %s\n", port, code, clip(hdrs, 300), clip(body, 200))
		return true
	}
	conn, e := net.DialTimeout("tcp", hostPort(port), 3*time.Second)
	if e != nil {
		fmt.Printf("  port %d: could not reconnect: %v\n", port, e)
		return false
	}
	defer conn.Close()
	_ = conn.SetReadDeadline(time.Now().Add(1500 * time.Millisecond))
	buf := make([]byte, 512)
	n, _ := conn.Read(buf)
	if n > 0 {
		fmt.Printf("  port %d: not HTTP (%v); sent %d bytes first: %q\n", port, err, n, buf[:n])
	} else {
		fmt.Printf("  port %d: open, not HTTP (%v), sends nothing first\n", port, err)
	}
	return false
}

// ---------------------------------------------------------------- generic dumps

func getShow(label string, port int, path string, auth bool) (int, string) {
	fmt.Printf("== %s  (GET :%d%s%s)\n", label, port, path, map[bool]string{true: ", authenticated", false: ""}[auth])
	var h map[string]string
	if auth {
		h = cersHeaders()
	}
	code, body, err := req("GET", fmt.Sprintf("http://%s%s", hostPort(port), path), h, nil)
	show(code, body, err)
	return code, body
}

func deviceCmds() map[string]string {
	code, body, err := cersGet("/getRemoteCommandList", true)
	if err != nil || code != 200 {
		return nil
	}
	out := map[string]string{}
	for _, t := range regexp.MustCompile(`<command\b[^>]*>`).FindAllString(body, -1) {
		n, v := attr(t, "name"), attr(t, "value")
		if n != "" && v != "" {
			out[n] = v
		}
	}
	return out
}

func listApps() [][2]string {
	code, body, err := req("GET", fmt.Sprintf("http://%s:%d/appslist", cfg.Host, portDIAL), nil, nil)
	if err != nil || code != 200 {
		return nil
	}
	var out [][2]string
	for _, blk := range regexp.MustCompile(`(?s)<app\b.*?</app>`).FindAllString(body, -1) {
		out = append(out, [2]string{tagVal(blk, "id"), tagVal(blk, "name")})
	}
	return out
}

func appStates() {
	apps := listApps()
	if len(apps) == 0 {
		fmt.Println("  no DIAL apps listed")
		fact("DIAL app list: none or unreachable")
		return
	}
	fact("DIAL apps listed: %d", len(apps))
	fmt.Printf("== DIAL state of each of the %d apps (one request every 0.3 s)\n", len(apps))
	for i, a := range apps {
		if i >= 80 {
			fmt.Println("  (stopping at 80 apps)")
			break
		}
		code, body, err := req("GET", fmt.Sprintf("http://%s:%d/apps/%s", cfg.Host, portDIAL, a[0]), nil, nil)
		if err != nil || code != 200 {
			fmt.Printf("  %-42s %-30s -> HTTP %d %v\n", a[0], a[1], code, err)
		} else {
			opt := regexp.MustCompile(`<options[^>]*>`).FindString(body)
			fmt.Printf("  %-42s %-30s -> state=%s  %s\n", a[0], a[1], tagVal(body, "state"), opt)
		}
		time.Sleep(300 * time.Millisecond)
	}
}

// ---------------------------------------------------------------- pairing

func registerPath() string {
	return fmt.Sprintf("/register?name=%s&registrationType=initial&deviceId=%s&wolSupport=true", cfg.Name, cfg.ClientID)
}

// registerOnce calls /register, retrying while the player says it is busy (HTTP 503).
func registerOnce() int {
	for try := 1; try <= 8; try++ {
		code, _, err := cersGet(registerPath(), true)
		if err != nil {
			fmt.Println("  register error:", err)
			return -1
		}
		if code == 503 {
			fmt.Printf("  player answered HTTP 503 (busy / still starting), waiting 8 s then retrying (%d/8)\n", try)
			time.Sleep(8 * time.Second)
			continue
		}
		return code
	}
	return 503
}

func pairWizard() bool {
	if !askYN("Pair with the player now? A PIN appears on the TV. Pairing is needed to test status and buttons.", true) {
		fact("Pairing: skipped by the tester")
		return false
	}
	cfg.PIN = ""
	code := registerOnce()
	fmt.Printf("  first register call -> HTTP %d  (401 is normal: it means 'show a PIN'; 200 means no PIN needed)\n", code)
	switch code {
	case 200:
		fact("Pairing: player accepted registration without a PIN")
		return true
	case 401:
	default:
		fact("Pairing: first register call returned HTTP %d", code)
		if code == 403 && askYN("  The player refuses everything (HTTP 403). Run the older-player check now? (about 2 minutes)", true) {
			runOldPlayerCheck()
		}
		fmt.Println("  Unexpected answer. Pairing skipped; the rest of the report will still run.")
		return false
	}
	for attempt := 1; attempt <= 3; attempt++ {
		pin := ask("Type the PIN shown on the TV (leave blank to skip pairing): ", "")
		if pin == "" {
			fact("Pairing: skipped at the PIN prompt")
			return false
		}
		cfg.PIN = pin
		c := registerOnce()
		if c == 200 {
			fmt.Println("  paired OK")
			fact("Pairing: OK on attempt %d", attempt)
			return true
		}
		fmt.Printf("  PIN not accepted (HTTP %d).\n", c)
		cfg.PIN = ""
		if c2 := registerOnce(); c2 != 401 {
			fmt.Printf("  asking for a new PIN returned HTTP %d\n", c2)
		}
	}
	fact("Pairing: failed after 3 PIN attempts")
	return false
}

// ---------------------------------------------------------------- state samples

func sample(label string, paired bool) {
	fmt.Printf("\n--- SAMPLE: %s  [%s]\n", label, time.Now().Format("15:04:05"))
	fmt.Println("  ports:", coreSummary())
	if paired {
		code, body, err := cersGet("/getStatus", true)
		if err != nil {
			fmt.Println("  getStatus error:", err)
		} else {
			fmt.Printf("  getStatus HTTP %d: %s\n", code, clip(body, 600))
			if code == 200 {
				fact("Sample %q: viewing=%v disc=%v", label, strings.Contains(body, `name="viewing"`), strings.Contains(body, `name="disc"`))
			}
		}
		code, body, err = cersGet("/getContentInformation", true)
		if err != nil {
			fmt.Println("  getContentInformation error:", err)
		} else {
			fmt.Printf("  getContentInformation HTTP %d: %s\n", code, clip(body, 800))
		}
	}
	c, b, e := req("GET", fmt.Sprintf("http://%s:%d/apps/%s", cfg.Host, portDIAL, videoApp), nil, nil)
	if e != nil || c != 200 {
		fmt.Printf("  DIAL video player: HTTP %d %v\n", c, e)
	} else {
		fmt.Println("  DIAL video player state:", tagVal(b, "state"))
		fact("Sample %q: DIAL video player = %s", label, tagVal(b, "state"))
	}
	cmdAVT(nil)
	cmdIRCCStatus(nil)
	if portState(10000) == "open" {
		code, _, body, err := httpProbe("POST", 10000, "/sony/avContent",
			`{"method":"getPlayingContentInfo","id":1,"params":[],"version":"1.0"}`, map[string]string{"Content-Type": "application/json"})
		fmt.Printf("  port 10000 getPlayingContentInfo -> HTTP %d err=%v %s\n", code, err, clip(body, 400))
	}
}

func playbackTest(paired bool) {
	if !askYN("Guided playback test? It samples the player while idle, playing and paused. You need a disc (or any video app).", true) {
		fact("Playback test: skipped")
		return
	}
	if paired {
		fmt.Println("  Sending the Home button so we start from the home screen.")
		sendCode("Home")
		time.Sleep(3 * time.Second)
	} else {
		pause("Put the player on its Home screen (no disc or app running).")
	}
	sample("idle at Home screen", paired)
	pause("Now start a disc or an app. Wait until the player shows its menu or starts playing.")
	sample("disc/app started", paired)
	pause("Make sure it is PLAYING (press Play on the player's remote).")
	sample("playing (remote)", paired)
	pause("Now press PAUSE on the player's remote.")
	sample("paused (remote)", paired)
	if paired {
		fmt.Println("  Now the tool presses Play, then Pause, the way Home Assistant would.")
		sendCode("Play")
		time.Sleep(3 * time.Second)
		sample("playing (sent by this tool)", paired)
		sendCode("Pause")
		time.Sleep(3 * time.Second)
		sample("paused (sent by this tool)", paired)
	}
	pause("Press STOP on the remote and then HOME so the player is back on the Home screen.")
	sample("back at Home screen", paired)
}

// ---------------------------------------------------------------- buttons

var skipButtons = map[string]bool{"Power": true, "Eject": true, "Netflix": true, "Confirm": true, "Home": true}

func buttonTest() {
	if !askYN("Press every remote button once to see which ones the player accepts? "+
		"(Skips Power, Eject, Confirm and Netflix. Menus may flicker on the TV.)", true) {
		fact("Button test: skipped")
		return
	}
	var names []string
	for k := range ircc {
		if !skipButtons[k] && k != "Favorites" && k != "Return" {
			names = append(names, k)
		}
	}
	sort.Strings(names)
	// Favorites goes almost last, with Return straight after it (Favorites may open a screen).
	names = append(names, "Favorites", "Return")
	ok, bad := 0, 0
	sendCode("Home")
	time.Sleep(2 * time.Second)
	for _, n := range names {
		if sendCode(n) {
			ok++
		} else {
			bad++
		}
		time.Sleep(900 * time.Millisecond)
	}
	sendCode("Stop")
	time.Sleep(time.Second)
	sendCode("Home")
	fmt.Printf("  buttons accepted: %d, rejected or failed: %d (HTTP 200 only means the player accepted the code, not that it did something)\n", ok, bad)
	fact("Button test: %d accepted, %d rejected/failed (of %d, plus Home; Power/Eject/Confirm/Netflix not sent)", ok, bad, len(names))
	if bad > 0 {
		fmt.Println("  If many failed, the player may not support these codes or pairing was lost.")
	}
}

// ---------------------------------------------------------------- standby + wake

func wakeAll() {
	mac := cfg.MAC
	if mac == "" {
		mac = ask("The player's MAC address was not found. Type it (aa-bb-cc-dd-ee-ff) or leave blank to skip: ", "")
		if mac == "" {
			return
		}
	}
	hw, err := net.ParseMAC(strings.ReplaceAll(mac, "-", ":"))
	if err != nil {
		fmt.Println("  bad MAC:", err)
		return
	}
	pkt := bytes.Repeat([]byte{0xff}, 6)
	for i := 0; i < 16; i++ {
		pkt = append(pkt, hw...)
	}
	var dsts []string
	dsts = append(dsts, "255.255.255.255:9", "255.255.255.255:7")
	if ip := net.ParseIP(cfg.Host).To4(); ip != nil {
		dsts = append(dsts, fmt.Sprintf("%d.%d.%d.255:9", ip[0], ip[1], ip[2]), cfg.Host+":9")
	}
	for _, d := range dsts {
		c, err := net.Dial("udp4", d)
		if err != nil {
			fmt.Printf("  magic packet to %s: error %v\n", d, err)
			continue
		}
		_, werr := c.Write(pkt)
		c.Close()
		fmt.Printf("  magic packet to %s: sent (err=%v)\n", d, werr)
	}
}

func standbyAndWake() {
	if !askYN("Standby and wake test? This shows what the player answers while off, and whether Wake-on-LAN turns it on. "+
		"You will turn it off with its own remote.", true) {
		fact("Standby/wake test: skipped")
		return
	}
	rs := ask("Is 'Remote Start' ON in the player's network settings? (on/off/unknown) [unknown]: ", "unknown")
	qs := ask("Is 'Quick Start' (fast boot) ON in the player's settings? (on/off/unknown) [unknown]: ", "unknown")
	fmt.Printf("  tester says: Remote Start=%s, Quick Start=%s\n", rs, qs)
	fact("Tester says Remote Start=%s, Quick Start=%s", rs, qs)

	pause("Press the Power button on the player's OWN remote to turn it off now. Then wait until the TV shows no signal / the light changes.")
	fmt.Println("  waiting 25 s for it to finish shutting down...")
	time.Sleep(25 * time.Second)
	standbyCheck("standby, ~25 s after power-off")
	fmt.Println("  waiting another 35 s...")
	time.Sleep(35 * time.Second)
	standbyCheck("standby, ~1 min after power-off")
	hits := ssdpSearch([]string{ircSvc, "upnp:rootdevice"}, 4*time.Second)
	n := 0
	for _, h := range hits {
		if h.ip == cfg.Host {
			n++
			fmt.Printf("  SSDP reply from the player while off: st=%s usn=%s\n", h.st, h.usn)
		}
	}
	fmt.Printf("  SSDP replies from the player while off: %d\n", n)
	fact("Standby: %d SSDP replies from the player", n)

	if isOff(rs) || isOff(qs) {
		fmt.Println("  Skipping the Wake-on-LAN test: Remote Start or Quick Start is off, so the player is not expected to wake this way.")
		fact("Wake-on-LAN: skipped because Remote Start or Quick Start is off")
		pause("Turn the player back on with its own remote, wait for the Home screen")
		return
	}
	if !askYN("Send Wake-on-LAN now and time how long the player takes to come back?", true) {
		pause("Turn the player back on with its remote, wait for the Home screen")
		return
	}
	wakeAll()
	start := time.Now()
	last := ""
	var cersUp time.Duration
	for time.Since(start) < 150*time.Second {
		time.Sleep(5 * time.Second)
		s := coreSummary()
		if s != last {
			fmt.Printf("  +%3ds  %s\n", int(time.Since(start).Seconds()), s)
			last = s
		}
		if cersUp == 0 && strings.Contains(s, "50002:open") {
			cersUp = time.Since(start)
		}
		if cersUp > 0 && time.Since(start) > cersUp+20*time.Second {
			break
		}
	}
	if cersUp > 0 {
		fmt.Printf("  RESULT: Wake-on-LAN worked; CERS port came up after about %d s\n", int(cersUp.Seconds()))
		fact("Wake-on-LAN: WORKED, CERS port open after ~%d s", int(cersUp.Seconds()))
		code, body, err := cersGet("/getSystemInformation", false)
		fmt.Printf("  getSystemInformation right after boot: HTTP %d err=%v %s\n", code, err, clip(body, 120))
	} else {
		fmt.Println("  RESULT: the player did not come back within 150 s after the magic packet")
		fact("Wake-on-LAN: did NOT bring the player back within 150 s")
		pause("Turn the player on with its own remote and wait for the Home screen")
	}
}

// isOff is true when the tester answered that a setting is off.
func isOff(a string) bool {
	a = strings.ToLower(strings.TrimSpace(a))
	return a == "off" || a == "no" || a == "n" || strings.HasPrefix(a, "off")
}

func standbyCheck(label string) {
	fmt.Printf("\n--- %s\n", label)
	st := scanLimited(scanSpecs())
	var open []string
	for _, s := range scanSpecs() {
		if st[s.port] == "open" {
			open = append(open, strconv.Itoa(s.port))
		}
	}
	fmt.Printf("  open ports while off: %s\n", map[bool]string{true: strings.Join(open, ", "), false: "none"}[len(open) > 0])
	var refused []string
	for _, sp := range scanSpecs() {
		if st[sp.port] == "refused" {
			refused = append(refused, strconv.Itoa(sp.port))
		}
	}
	if len(refused) > 0 {
		fmt.Printf("  %d ports refused the connection (the host answers but nothing listens): %s\n", len(refused), strings.Join(refused, ", "))
	}
	fact("%s: open ports = %s", label, map[bool]string{true: strings.Join(open, ","), false: "none"}[len(open) > 0])
	if st[10000] == "open" {
		probeJSON(10000)
	}
	if st[50002] == "open" {
		code, _, err := cersGet("/getSystemInformation", false)
		fmt.Printf("  getSystemInformation while off: HTTP %d err=%v\n", code, err)
	}
}

// ---------------------------------------------------------------- the report

func runReport() {
	noSave = true
	cfg.PIN = ""
	start := time.Now()

	// Everything printed from here on is also kept for the report file.
	orig := os.Stdout
	rp, wp, err := os.Pipe()
	if err != nil {
		fmt.Println("cannot capture output:", err)
		return
	}
	os.Stdout = wp
	done := make(chan struct{})
	go func() {
		_, _ = io.Copy(io.MultiWriter(orig, &repCap), rp)
		close(done)
	}()
	finish := func() {
		_ = wp.Close()
		<-done
		os.Stdout = orig
	}

	fmt.Println("###############################################################")
	fmt.Println("  Sony Blu-ray player test report")
	fmt.Println("  sonytool version", toolVersion)
	fmt.Println("###############################################################")
	fmt.Print(`
This program checks your Sony Blu-ray player over your home network and saves what it
finds to a text file in your Downloads folder. Please send that file back.

Before you start:
  * Turn the player ON and wait for its Home screen.
  * Take any disc out, and close any app.
  * Keep this PC on the same network (Wi-Fi or cable) as the player.
  * Do not use the player's remote until the program asks you to.

The test takes about 5 to 10 minutes. It only reads information and presses harmless
buttons (never Power, Eject or Confirm), and only after asking. MAC addresses are partly
hidden in the saved file. Your PIN is not saved anywhere.
`)
	model := ask("What is the player's model number (e.g. BDP-S3700, UBP-X800)? ", "unknown")
	fw := ask("Software version, if you know it (Settings > System > System Information) [skip]: ", "unknown")
	pause("Ready? Player is on and showing the Home screen.")

	section("1. This computer and the answers you gave")
	fmt.Println("  tool version:", toolVersion)
	fmt.Println("  date:", time.Now().Format(time.RFC1123))
	fmt.Println("  system:", runtime.GOOS, runtime.GOARCH, runtime.Version())
	fmt.Println("  player model (typed):", model)
	fmt.Println("  player software version (typed):", fw)
	reportPath = filepath.Join(downloadsDir(), fmt.Sprintf("sony-bluray-report-%s-%s.txt", time.Now().Format("20060102-150405"), safeName(model)))
	fact("Model (typed): %s; software: %s", model, fw)

	section("2. Finding the player on the network (SSDP)")
	hits := ssdpSearch(ssdpTargets, 6*time.Second)
	fmt.Printf("  %d SSDP replies in total from %d devices\n", len(hits), countIPs(hits))
	for _, h := range hits {
		if looksSony(h) {
			fmt.Printf("  %-15s st=%s\n                  usn=%s\n                  location=%s\n                  server=%s\n", h.ip, h.st, h.usn, h.loc, h.server)
		}
	}
	cfg.Host = chooseHost(hits)
	fmt.Println("  using player at", cfg.Host)
	fmt.Println("  this PC's address toward the player:", localIP())
	fmt.Println("  (SSDP replies from the chosen player are listed above if it answered; the matcher in the integration looks for st=" + ircSvc + " and modelName 'Blu-ray Disc Player')")
	mine := 0
	for _, h := range hits {
		if h.ip == cfg.Host {
			mine++
		}
	}
	fact("SSDP: %d replies from the player (%d replies from all devices)", mine, len(hits))

	section("3. Which network ports are open")
	specs := scanSpecs()
	fmt.Printf("  checking %d ports a few at a time (about 20 s)...\n", len(specs))
	states := scanLimited(specs)
	for _, cp := range []int{portIRCC, portCERS, portDMR} {
		for try := 1; try <= 3 && states[cp] == "timeout"; try++ {
			fmt.Printf("  port %d did not answer; trying again in 3 s (%d/3)...\n", cp, try)
			time.Sleep(3 * time.Second)
			states[cp] = portState(cp)
			if states[cp] == "open" {
				fmt.Printf("  port %d answered on retry %d (the player was slow to respond at first)\n", cp, try)
				fact("Port %d was slow: answered only on retry %d of the first scan", cp, try)
			}
		}
	}
	var open []int
	for _, s := range specs {
		st := states[s.port]
		if st == "open" {
			open = append(open, s.port)
		}
		if st != "timeout" || s.note != "" {
			fmt.Printf("  %-6d %-8s %s\n", s.port, st, s.note)
		}
	}
	fmt.Println("  (ports not listed above timed out)")
	var os_ []string
	for _, p := range open {
		os_ = append(os_, strconv.Itoa(p))
	}
	fact("Open ports: %s", strings.Join(os_, ", "))
	if states[portCERS] != "open" {
		fmt.Println("  !! The main control port (50002) is not open. Is the player on and fully started? The report will continue anyway.")
		fact("WARNING: CERS port 50002 was not open at the start")
	}

	section("4. What the open ports are")
	known := map[int]bool{portIRCC: true, portCERS: true, portDIAL: true, portDMR: true, 50201: true}
	unknown := 0
	for _, p := range open {
		step(fmt.Sprintf("describe %d", p), func() {
			describeOpen(p)
			time.Sleep(200 * time.Millisecond)
		})
		if !known[p] && p != 10000 {
			unknown++
		}
	}
	if states[10000] == "open" {
		step("json 10000", func() { probeJSON(10000) })
		step("paths 10000", func() { cmdPaths([]string{"10000"}) })
		fact("Port 10000 is OPEN on this player")
	} else {
		fmt.Printf("  port 10000: %s (the JSON API another project describes is not available on this player)\n", states[10000])
		fact("Port 10000: %s", states[10000])
	}
	extra := 0
	for _, p := range open {
		if known[p] || p == 10000 || extra >= 3 {
			continue
		}
		extra++
		step(fmt.Sprintf("paths %d", p), func() { cmdPaths([]string{strconv.Itoa(p)}) })
		step(fmt.Sprintf("rawhttp %d", p), func() { rawHTTPMatrix(p) })
	}

	section("5. Information that needs no pairing")
	step("sysinfo", func() {
		cmdInfo(nil)
		code, body, _ := cersGet("/getSystemInformation", false)
		if code == 200 {
			fact("System information: generation=%s name=%s remote types=%d",
				tagVal(body, "generation"), tagVal(body, "name"), strings.Count(body, "<remoteType"))
			fact("WOL advertised in system info: %v", strings.Contains(body, `name="WOL"`))
		}
	})
	step("dial.xml", func() { getShow("DIAL device description", 50201, "/dial.xml", false) })
	step("Ircc.xml", func() { getShow("IRCC device description", portIRCC, "/Ircc.xml", false) })
	step("dmr.xml", func() { getShow("DLNA renderer description", portDMR, "/dmr.xml", false) })
	step("actionList", func() { getShow("CERS action list", portCERS, "/actionList", false) })
	step("dial", cmdDialAll)
	step("apps", func() { cmdApps(nil) })
	step("app states", appStates)
	step("avt", func() { cmdAVT(nil) })
	step("ircc", func() { cmdIRCCStatus(nil) })

	section("6. Pairing")
	paired := false
	step("pair", func() { paired = pairWizard() })

	if paired {
		section("7. Information that needs pairing")
		step("getStatus", func() { cmdStatus(nil) })
		step("getContentInformation", func() { cmdContent(nil) })
		step("actionList auth", func() { getShow("CERS action list (paired)", portCERS, "/actionList", true) })
		step("getText", func() { getShow("CERS getText", portCERS, "/getText", true) })
		step("getHistoryList", func() { getShow("CERS getHistoryList", portCERS, "/getHistoryList", true) })
		step("cmds", func() {
			cmdCmds(nil)
			dc := deviceCmds()
			fact("Remote command list from the player: %d commands", len(dc))
			var extra, missing []string
			for n := range dc {
				found := false
				for k := range ircc {
					if strings.EqualFold(k, n) {
						found = true
					}
				}
				if !found {
					extra = append(extra, n)
				}
			}
			for k := range ircc {
				found := false
				for n := range dc {
					if strings.EqualFold(k, n) {
						found = true
					}
				}
				if !found {
					missing = append(missing, k)
				}
			}
			sort.Strings(extra)
			sort.Strings(missing)
			fact("Commands on this player but not in our table: %s", orNone(extra))
			fact("Commands in our table but not on this player: %s", orNone(missing))
			// codes that differ from ours
			var diff []string
			for n, v := range dc {
				for k, ov := range ircc {
					if strings.EqualFold(k, n) && ov != v {
						diff = append(diff, n)
					}
				}
			}
			sort.Strings(diff)
			fact("Commands whose code differs from ours: %s", orNone(diff))
		})
	} else {
		fmt.Println("\n(Sections that need pairing were skipped.)")
	}

	section("8. Playback states")
	step("playback", func() { playbackTest(paired) })

	if paired {
		section("9. Remote buttons")
		step("buttons", buttonTest)
	}

	section("10. Standby and Wake-on-LAN")
	step("standby", standbyAndWake)

	section("11. Anything else")
	notes := ask("Anything odd you noticed, or other info for us (optional, one line): ", "")
	if notes != "" {
		fmt.Println("  tester notes:", notes)
		fact("Tester notes: %s", notes)
	}

	section("SUMMARY")
	fmt.Printf("  model typed: %s, tool version %s, run took %d s\n", model, toolVersion, int(time.Since(start).Seconds()))
	for _, f := range facts {
		fmt.Println("  *", f)
	}
	fmt.Println("\n  End of report.")

	finish()

	saveReport()
	if _, err := os.Stat(reportPath); err != nil {
		fmt.Println("\nCOULD NOT SAVE THE REPORT:", err)
	} else {
		fmt.Println("\nReport saved to:", reportPath)
		fmt.Println("Please send that file back. Thank you!")
	}
	pause("Press Enter to close this window")
}

func cmdDialAll() {
	cmdDial(nil)
}

func orNone(s []string) string {
	if len(s) == 0 {
		return "none"
	}
	return strings.Join(s, ", ")
}

func countIPs(h []ssdpHit) int {
	m := map[string]bool{}
	for _, x := range h {
		m[x.ip] = true
	}
	return len(m)
}

func safeName(s string) string {
	s = regexp.MustCompile(`[^A-Za-z0-9._-]+`).ReplaceAllString(s, "-")
	s = strings.Trim(s, "-")
	if s == "" {
		return "player"
	}
	if len(s) > 30 {
		s = s[:30]
	}
	return s
}

// rawHTTPMatrix sends a handful of differently shaped HTTP-like requests over a plain TCP connection
// and prints each full reply (status line, headers and the start of the body). It is for identifying
// services that answer an ordinary GET with an error, such as HTTP 400.
func rawHTTPMatrix(port int) {
	host := hostPort(port)
	ua := "Linux/3.10 UPnP/1.0 Sony-BDP/2.0"
	reqs := []struct{ name, text string }{
		{"GET / HTTP/1.0, no headers", "GET / HTTP/1.0\r\n\r\n"},
		{"GET / HTTP/1.1 with Host", "GET / HTTP/1.1\r\nHost: " + host + "\r\n\r\n"},
		{"GET / with Sony-like User-Agent", "GET / HTTP/1.1\r\nHost: " + host + "\r\nUser-Agent: " + ua + "\r\n\r\n"},
		{"OPTIONS *", "OPTIONS * HTTP/1.1\r\nHost: " + host + "\r\n\r\n"},
		{"HEAD /", "HEAD / HTTP/1.1\r\nHost: " + host + "\r\n\r\n"},
		{"POST / empty", "POST / HTTP/1.1\r\nHost: " + host + "\r\nContent-Length: 0\r\n\r\n"},
		{"POST / SOAP-style", "POST / HTTP/1.1\r\nHost: " + host + "\r\nContent-Type: text/xml; charset=\"utf-8\"\r\nSOAPACTION: \"\"\r\nContent-Length: 0\r\n\r\n"},
		{"POST / JSON-style", "POST / HTTP/1.1\r\nHost: " + host + "\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}"},
		{"SUBSCRIBE / (UPnP events)", "SUBSCRIBE / HTTP/1.1\r\nHost: " + host + "\r\nNT: upnp:event\r\nTIMEOUT: Second-30\r\nCALLBACK: <http://127.0.0.1:9/>\r\n\r\n"},
		{"M-SEARCH * over TCP", "M-SEARCH * HTTP/1.1\r\nHost: " + host + "\r\nMAN: \"ssdp:discover\"\r\nMX: 1\r\nST: ssdp:all\r\n\r\n"},
	}
	fmt.Printf("  -- %d differently shaped requests to port %d, one at a time\n", len(reqs), port)
	for _, r := range reqs {
		conn, err := net.DialTimeout("tcp", host, 3*time.Second)
		if err != nil {
			fmt.Printf("  [%s] connect error: %v\n", r.name, err)
			continue
		}
		_, _ = conn.Write([]byte(r.text))
		_ = conn.SetReadDeadline(time.Now().Add(2500 * time.Millisecond))
		var buf bytes.Buffer
		tmp := make([]byte, 2048)
		for buf.Len() < 4096 {
			n, rerr := conn.Read(tmp)
			buf.Write(tmp[:n])
			if rerr != nil {
				break
			}
		}
		conn.Close()
		reply := strings.ReplaceAll(buf.String(), "\r\n", " | ")
		reply = strings.ReplaceAll(reply, "\n", " | ")
		if len(reply) > 700 {
			reply = reply[:700] + "..."
		}
		if reply == "" {
			reply = "(no reply)"
		}
		fmt.Printf("  [%s]\n      -> %s\n", r.name, reply)
		time.Sleep(400 * time.Millisecond)
	}
}
