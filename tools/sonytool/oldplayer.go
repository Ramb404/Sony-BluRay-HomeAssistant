package main

import (
	"crypto/rand"
	"encoding/base64"
	"encoding/binary"
	"fmt"
	"html"
	"io"
	"net"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"time"
)

// Some older players (the 2010 generation, e.g. BDP-S470) answer HTTP 403 to every request on the
// control port, so the usual pairing never starts. Other code that controls Sony devices of that age
// (KHerron/SonyAPILib, alexmohr/sonyapilib, the openHAB Sony binding, chr15m/media-remote,
// lmc/ruby-cers-tv) differs from this tool in these ways, and this check tries each of them:
//
//   - they read the player's own description (Ircc.xml) and follow the action list address in it,
//     instead of assuming one;
//   - the action list says which "register" address and mode to use (mode 1 and 2 need no PIN);
//   - they name themselves like Sony's apps did, e.g. "MediaRemote:aa-bb-cc-dd-ee-ff";
//   - on some devices of that time the same interface is on port 80, under /cers/.
//
// It runs once with the player at its normal screen and, if nothing answers, once with the player's
// "BD Remote Device Registration" screen open. Finally it can try a remote button without pairing.
// The register requests ask the player to remember a device (removable in the player's settings).

// identity is one way of naming this computer to the player.
type identity struct {
	label string
	id    string
	info  string
	agent string
}

// randomMAC is a made-up, locally administered address, so the real one of this computer is not sent.
func randomMAC() string {
	b := make([]byte, 6)
	_, _ = rand.Read(b)
	b[0] = (b[0] | 0x02) &^ 0x01
	return fmt.Sprintf("%02x-%02x-%02x-%02x-%02x-%02x", b[0], b[1], b[2], b[3], b[4], b[5])
}

func oldIdentities() []identity {
	mac := randomMAC()
	// The Media Remote strings are copied from captures of Sony's apps published in chr15m/media-remote
	// (Android) and lmc/ruby-cers-tv (iPhone). Sony's instructions for these players name that app.
	return []identity{
		{"Media Remote app, Android", "MediaRemote:" + mac, "Android4.0.4/MediaRemoteForAndroid3.4.3/SoftwinerEvb",
			"Dalvik/1.6.0 (Linux; U; Android 4.0.4; SoftwinerEvb Build/IMM76D)"},
		{"Media Remote app, iPhone", "MediaRemote:" + mac, "iPhone OS5.0.1/3.0.1/iPhone3,3",
			"MediaRemote/3.0.1 CFNetwork/548.0.4 Darwin/11.0.0"},
		{"TVSideView style", "TVSideView:" + mac, "Android4.03/TVSideViewForAndroid2.7.1/EVO",
			"Dalvik/1.6.0 (Linux; u; Android 4.0.3; EVO Build/IML74K)"},
		{"address only", mac, mac, ""},
		{"this tool's own name", cfg.ClientID, cfg.ClientID, ""},
	}
}

func (i identity) headers(pin string) map[string]string {
	h := map[string]string{"X-CERS-DEVICE-ID": i.id, "X-CERS-DEVICE-INFO": i.info}
	if i.agent != "" {
		h["User-Agent"] = i.agent
	}
	if pin != "" {
		h["Authorization"] = "Basic " + base64.StdEncoding.EncodeToString([]byte(":"+pin))
	}
	return h
}

func urlProbe(method, address, body string, hdr map[string]string) (int, string, error) {
	var rd io.Reader = http.NoBody
	if body != "" {
		rd = strings.NewReader(body)
	}
	r, err := http.NewRequest(method, address, rd)
	if err != nil {
		return 0, "", err
	}
	for k, v := range hdr {
		r.Header[k] = []string{v}
	}
	resp, err := hc3.Do(r)
	if err != nil {
		return 0, "", err
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	return resp.StatusCode, string(b), nil
}

// onPlayer resolves an address the player advertised, always against the player itself:
// nothing is ever sent to another computer because a description named one.
func onPlayer(advertised string, fallbackPort int) string {
	u, err := url.Parse(strings.TrimSpace(html.UnescapeString(advertised)))
	if err != nil {
		return ""
	}
	port := u.Port()
	if port == "" {
		if u.Host != "" {
			port = "80"
		} else {
			port = fmt.Sprint(fallbackPort)
		}
	}
	path := u.EscapedPath()
	if !strings.HasPrefix(path, "/") {
		path = "/" + path
	}
	if u.RawQuery != "" {
		path += "?" + u.RawQuery
	}
	return "http://" + net.JoinHostPort(cfg.Host, port) + path
}

type playerDesc struct {
	actionList string   // full address, or ""
	irccURL    string   // full address
	categories []string // base64 IRCC categories
}

var (
	actionListRE = regexp.MustCompile(`(?s)<(?:av:)?X_CERS_ActionList_URL[^>]*>(.*?)</`)
	categoryRE   = regexp.MustCompile(`(?s)<(?:av:)?X_CategoryInfo[^>]*>\s*(.*?)\s*</`)
	serviceRE    = regexp.MustCompile(`(?s)<service>.*?</service>`)
	actionRE     = regexp.MustCompile(`<action\s[^>]*>`)
)

func readDescription() playerDesc {
	d := playerDesc{irccURL: fmt.Sprintf("http://%s/upnp/control/IRCC", hostPort(portIRCC))}
	places := []string{
		fmt.Sprintf("http://%s/Ircc.xml", hostPort(portIRCC)),
		fmt.Sprintf("http://%s/dmr.xml", hostPort(portDMR)),
	}
	// Whatever else the player announces on the network.
	for _, h := range ssdpSearch(ssdpTargets, 4*time.Second) {
		if h.ip == cfg.Host && h.loc != "" {
			places = append(places, onPlayer(h.loc, portIRCC))
		}
	}
	seen := map[string]bool{}
	for _, at := range places {
		if at == "" || seen[at] {
			continue
		}
		seen[at] = true
		code, body, err := urlProbe("GET", at, "", nil)
		if err != nil {
			fmt.Printf("  %s: %v\n", at, err)
			continue
		}
		fmt.Printf("  %s -> HTTP %d\n", at, code)
		if code != 200 {
			continue
		}
		fmt.Printf("      %s\n", clip(body, 5000))
		if m := actionListRE.FindStringSubmatch(body); m != nil && d.actionList == "" {
			d.actionList = onPlayer(m[1], portCERS)
			fact("Older-player check: action list address advertised: %s", strings.TrimSpace(m[1]))
		}
		for _, blk := range serviceRE.FindAllString(body, -1) {
			if strings.Contains(tagVal(blk, "serviceType"), "IRCC") {
				if c := tagVal(blk, "controlURL"); c != "" {
					d.irccURL = onPlayer(c, portIRCC)
				}
			}
		}
		for _, m := range categoryRE.FindAllStringSubmatch(body, -1) {
			d.categories = append(d.categories, m[1])
		}
	}
	return d
}

type playerAction struct{ mode, url string }

func parseActions(body, listAddress string) map[string]playerAction {
	out := map[string]playerAction{}
	for _, tag := range actionRE.FindAllString(body, -1) {
		name := attr(tag, "name")
		if name == "" {
			continue
		}
		at := attr(tag, "url")
		if at == "" {
			at = listAddress + "?action=" + url.QueryEscape(name)
		}
		out[name] = playerAction{attr(tag, "mode"), onPlayer(at, portCERS)}
	}
	return out
}

func withQuery(address, query string) string {
	sep := "?"
	if strings.Contains(address, "?") {
		sep = "&"
	}
	return address + sep + query
}

type registration struct {
	who     identity
	url     string
	code    int
	actions map[string]playerAction
}

// tryRegistering works through the identities until one gets past "forbidden". It returns nil if none do.
// web adds the addresses some devices have on port 80.
func tryRegistering(d playerDesc, ids []identity, web bool) *registration {
	lists := []string{fmt.Sprintf("http://%s/actionList", hostPort(portCERS))}
	if d.actionList != "" && d.actionList != lists[0] {
		lists = append([]string{d.actionList}, lists...)
	}
	standard := []playerAction{{"", fmt.Sprintf("http://%s/register", hostPort(portCERS))}}
	if web {
		if at := fmt.Sprintf("http://%s/cers/ActionList.xml", hostPort(80)); at != d.actionList {
			lists = append(lists, at)
		}
		standard = append(standard, playerAction{"", fmt.Sprintf("http://%s/cers/api/register", hostPort(80))})
	}
	answers := map[string]int{}
	report := func(label, at string, h map[string]string) (int, string) {
		code, body, err := urlProbe("GET", at, "", h)
		time.Sleep(time.Second)
		if err != nil {
			fmt.Printf("  %-52s error: %v\n", label, err)
			return 0, ""
		}
		answers[fmt.Sprint(code)]++
		mark := ""
		if code != 403 {
			mark = "   <<<<< not 403"
		}
		fmt.Printf("  %-52s HTTP %d%s\n", label, code, mark)
		if code != 403 && strings.TrimSpace(body) != "" {
			fmt.Printf("      %s\n", clip(body, 1500))
		}
		return code, body
	}
	defer func() { fact("Older-player check: answers by HTTP status: %v", answers) }()
	short := func(at string) string { return strings.TrimPrefix(at, "http://"+cfg.Host) }

	for _, who := range ids {
		fmt.Println("\n  as: " + who.label)
		actions := map[string]playerAction{}
		var targets []playerAction
		for _, at := range lists {
			code, body := report("action list "+short(at), at, who.headers(""))
			if code != 200 {
				continue
			}
			for name, a := range parseActions(body, at) {
				if _, ok := actions[name]; !ok {
					actions[name] = a
				}
				if name == "register" {
					fact("Older-player check: action list %s gives register mode %q", short(at), a.mode)
					targets = append(targets, a)
				}
			}
		}
		tried := map[string]bool{}
		for _, to := range append(targets, standard...) {
			if tried[to.url] {
				continue
			}
			tried[to.url] = true
			common := "name=" + url.QueryEscape(cfg.Name) + "&deviceId=" + url.QueryEscape(who.id) + "&registrationType="
			queries := []struct{ mode, label, q string }{
				{"3", "initial, wolSupport", common + "initial&wolSupport=true"},
				{"1", "initial", common + "initial"},
				{"2", "new", common + "new"},
			}
			for i, q := range queries { // the mode the player asked for goes first
				if q.mode == to.mode && i > 0 {
					queries[0], queries[i] = queries[i], queries[0]
				}
			}
			for _, q := range queries {
				label := fmt.Sprintf("register %s (%s)", short(to.url), q.label)
				code, _ := report(label, withQuery(to.url, q.q), who.headers(""))
				if code == 200 || code == 401 {
					fact("Older-player check: %s got HTTP %d with %s", label, code, who.label)
					return &registration{who, withQuery(to.url, q.q), code, actions}
				}
			}
		}
	}
	// One other address shape, seen on some players.
	code, _ := report("?action=register on the root address",
		fmt.Sprintf("http://%s/?action=register&name=%s&registrationType=initial&deviceId=%s",
			hostPort(portCERS), url.QueryEscape(cfg.Name), url.QueryEscape(ids[0].id)), ids[0].headers(""))
	if code == 200 || code == 401 {
		fact("Older-player check: ?action=register got HTTP %d", code)
	}
	return nil
}

// besideRegister is where a command is usually found when no action list names it: next to "register".
func besideRegister(register, name string) string {
	at, _, _ := strings.Cut(register, "?")
	if dir, ok := strings.CutSuffix(at, "/register"); ok {
		return dir + "/" + name
	}
	return fmt.Sprintf("http://%s/%s", hostPort(portCERS), name)
}

func hasPort(list, port string) bool {
	for _, p := range strings.Fields(list) {
		if p == port {
			return true
		}
	}
	return false
}

// afterRegistering finishes a PIN if one is asked for, then reads what the player now answers.
func afterRegistering(r *registration) {
	pin := ""
	if r.code == 401 {
		pin = ask("\nThe player may be showing a PIN on the TV. Type it here (or press Enter to skip): ", "")
		if pin == "" {
			fact("Older-player check: a PIN was asked for and not entered")
			return
		}
		code, _, err := urlProbe("GET", r.url, "", r.who.headers(pin))
		fmt.Printf("  register with the PIN -> HTTP %d %v\n", code, err)
		fact("Older-player check: register with PIN got HTTP %d", code)
		if code != 200 {
			return
		}
	}
	for _, name := range []string{"getSystemInformation", "getRemoteCommandList", "getStatus"} {
		at := besideRegister(r.url, name)
		if a, ok := r.actions[name]; ok {
			at = a.url
		}
		code, body, err := urlProbe("GET", at, "", r.who.headers(pin))
		if err != nil {
			fmt.Printf("  %s error: %v\n", name, err)
			continue
		}
		fmt.Printf("  %s -> HTTP %d\n      %s\n", name, code, clip(body, 4000))
		fact("Older-player check: after registering, %s got HTTP %d", name, code)
		time.Sleep(time.Second)
	}
}

// arrowCodes returns the codes for one arrow key: the usual one, then one for each category the player lists.
func arrowCodes(categories []string, button byte, usual string) []string {
	codes := []string{usual}
	for _, c := range categories {
		raw, err := base64.StdEncoding.DecodeString(c)
		if err != nil || len(raw) != 6 {
			continue
		}
		b := make([]byte, 13)
		binary.BigEndian.PutUint32(b[0:], uint32(binary.BigEndian.Uint16(raw[0:2])))
		copy(b[4:8], raw[2:6])
		binary.BigEndian.PutUint32(b[8:], uint32(button))
		b[12] = 3
		code := base64.StdEncoding.EncodeToString(b)
		if code != codes[0] {
			codes = append(codes, code)
		}
	}
	return codes
}

func pressUnpaired(address, code string, h map[string]string) (int, string) {
	env := `<?xml version="1.0" encoding="utf-8"?>` +
		`<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">` +
		`<s:Body><u:X_SendIRCC xmlns:u="` + ircSvc + `"><IRCCCode>` + code + `</IRCCCode></u:X_SendIRCC></s:Body></s:Envelope>`
	hdr := map[string]string{"Content-Type": `text/xml; charset="utf-8"`, "SOAPACTION": `"` + ircSvc + `#X_SendIRCC"`}
	for k, v := range h {
		hdr[k] = v
	}
	st, body, err := urlProbe("POST", address, env, hdr)
	if err != nil {
		return 0, err.Error()
	}
	return st, body
}

// tryButtons sends the Right arrow without pairing, in several ways, until the TV reacts.
func tryButtons(d playerDesc, ids []identity) {
	fmt.Println("\nSome players take remote buttons on port 50001 even though they refuse to pair.")
	if !askYN("Try pressing the Right arrow? Leave the player on its Home screen and watch the TV.", true) {
		fact("Older-player check: button test skipped")
		return
	}
	ways := []struct {
		label string
		h     map[string]string
	}{{"no name", nil}}
	for _, i := range ids {
		ways = append(ways, struct {
			label string
			h     map[string]string
		}{i.label, i.headers("")})
	}
	for _, code := range arrowCodes(d.categories, 60, ircc["Right"]) {
		for _, w := range ways {
			st, body := pressUnpaired(d.irccURL, code, w.h)
			fmt.Printf("  Right %s as %-30s HTTP %d  %s\n", code, w.label, st, clip(body, 300))
			time.Sleep(time.Second)
			if st == 200 && askYN("  Did the highlight on the TV move to the right?", false) {
				fact("Older-player check: BUTTONS WORK without pairing: code %s, %s, %s", code, w.label, d.irccURL)
				return
			}
		}
	}
	fact("Older-player check: no button press was seen on the TV")
}

func openPorts() string {
	res := scanLimited(append(scanSpecs(), portSpec{8000, ""}, portSpec{9090, ""}))
	var open []string
	for p := 1; p <= 65535; p++ {
		if res[p] == "open" {
			open = append(open, fmt.Sprint(p))
		}
	}
	return strings.Join(open, " ")
}

func runOldPlayerCheck() {
	fmt.Println("Older-player check. The player answers HTTP 403 to everything, so the normal pairing cannot start.")
	fmt.Println("This introduces itself to the player in several ways. It may ask the player to remember a device")
	fmt.Println("called", cfg.Name, "(which can be removed in the player's settings).")
	pause("\nTurn the player on and leave it on its Home menu, then")

	fmt.Println("\n--- 1. what the player says about itself  [" + time.Now().Format("15:04:05") + "]")
	before := openPorts()
	fmt.Println("  open ports:", before)
	d := readDescription()
	ids := oldIdentities()

	fmt.Println("\n--- 2. registering, player at its normal screen  [" + time.Now().Format("15:04:05") + "]")
	got := tryRegistering(d, ids, hasPort(before, "80"))

	if got == nil {
		fmt.Println("\nNow on the PLAYER: Setup > Network Settings > BD Remote Device Registration")
		fmt.Println("(some models call it 'Media Remote Device Registration'). Choose to start the")
		fmt.Println("registration, so the player shows it is searching or waiting for a device.")
		screen := ask("Describe in a few words what the player's screen says (or type 'none' if you cannot find it): ", "")
		fact("Older-player check: registration screen says: %s", screen)
		if strings.ToLower(strings.TrimSpace(screen)) != "none" {
			pause("When the player is waiting, press Enter here and keep that screen open until this finishes.")
			fmt.Println("\n--- 3. registering, registration screen open  [" + time.Now().Format("15:04:05") + "]")
			during := openPorts()
			fmt.Println("  open ports:", during)
			if during != before {
				fact("Older-player check: open ports changed with the registration screen: %q -> %q", before, during)
				d = readDescription()
			}
			got = tryRegistering(d, ids, hasPort(during, "80"))
		}
		fact("Older-player check: TV showed: %s",
			ask("\nDid anything appear on the TV during this (a PIN, a message, a device list)? One line: ", ""))
	}

	if got != nil {
		fmt.Println("\n*** The player answered. This is the important part. ***")
		afterRegistering(got)
	} else {
		fmt.Println("\nThe player refused every registration.")
		pause("Close the registration screen and go to the player's Home screen, then")
		tryButtons(d, ids)
	}
	fmt.Println("\nDone. Please send the report file back.")
}

func cmdOldPlayer(_ []string) {
	if !needHost() {
		return
	}
	save, finish, _, ok := beginCapture("sony-bluray-oldplayer-")
	if !ok {
		return
	}
	defer finish()
	fmt.Println("##### Older-player check   tool version", toolVersion, "  ", time.Now().Format(time.RFC3339))
	fmt.Println("host:", cfg.Host)
	facts = nil
	runOldPlayerCheck()
	fmt.Println("\n--- summary")
	for _, f := range facts {
		fmt.Println("  " + f)
	}
	save()
}
