package main

import (
	"fmt"
	"net/url"
	"regexp"
	"strings"
	"time"
)

// Some older players (the 2010 generation, e.g. BDP-S470) answer HTTP 403 to every request on the
// control port, so the usual pairing never starts. These players may only accept a new device while
// their own "BD Remote Device Registration" screen is open, and may use "/?action=<name>" addresses.
// This check sends a short list of GET requests with a few header variants, once with the player at
// its normal screen and once with the registration screen open, and prints every answer.
// Only the register requests can change anything: they ask the player to remember a device called
// SonyTool, which can be removed in the player's own settings.

type oldProbe struct {
	label string
	path  string
	mode  string // "h1" our headers, "none", "app" (headers plus a Sony-app style User-Agent)
}

func oldPlayerProbes() []oldProbe {
	name := url.QueryEscape(cfg.Name)
	id := url.QueryEscape(cfg.ClientID)
	reg := fmt.Sprintf("name=%s&registrationType=initial&deviceId=%s&wolSupport=true", name, id)
	return []oldProbe{
		{"root", "/", "h1"},
		{"action list", "/actionList", "h1"},
		{"system information", "/getSystemInformation", "h1"},
		{"?action=getSystemInformation", "/?action=getSystemInformation", "h1"},
		{"?action=getStatus", "/?action=getStatus", "h1"},
		{"register (usual address)", "/register?" + reg, "h1"},
		{"register (usual address, no headers)", "/register?" + reg, "none"},
		{"register (usual address, app-style agent)", "/register?" + reg, "app"},
		{"?action=register", "/?action=register&" + reg, "h1"},
		{"?action=register, no headers", "/?action=register&" + reg, "none"},
		{"?action=register, app-style agent", "/?action=register&" + reg, "app"},
	}
}

func oldPlayerPhase(title string) (nonForbidden []string) {
	fmt.Println("\n--- " + title + "  [" + time.Now().Format("15:04:05") + "]")
	for _, p := range oldPlayerProbes() {
		h := map[string]string{}
		switch p.mode {
		case "h1":
			h = cersHeaders()
		case "app":
			h = cersHeaders()
			h["User-Agent"] = "TVSideView/1.0 (Android)"
		}
		code, hdrs, body, err := httpProbe("GET", portCERS, p.path, "", h)
		if err != nil {
			fmt.Printf("  %-44s error: %v\n", p.label, err)
			time.Sleep(time.Second)
			continue
		}
		mark := ""
		if code != 403 {
			mark = "   <<<<< not 403"
			nonForbidden = append(nonForbidden, fmt.Sprintf("%s -> HTTP %d", p.label, code))
		}
		fmt.Printf("  %-44s HTTP %d%s\n", p.label, code, mark)
		if code != 403 {
			fmt.Printf("      headers: %s\n      body: %s\n", clip(hdrs, 400), clip(body, 700))
		}
		time.Sleep(time.Second)
	}
	return nonForbidden
}

var actionListRE = regexp.MustCompile(`(?s)<av:(X_CERS_ActionList_URL|X_Remote_Type|X_UNR_Version)>(.*?)</av:`)

func runOldPlayerCheck() {
	fmt.Println("Older-player check. The player answers HTTP 403 to everything, so the normal pairing cannot start.")
	fmt.Println("This sends about 11 harmless GET requests twice. The register ones ask the player to remember a")
	fmt.Println("device called", cfg.Name, "(it pairs nothing and can be removed in the player's settings).")

	if code, _, body, err := httpProbe("GET", portIRCC, "/Ircc.xml", "", nil); err == nil && code == 200 {
		for _, m := range actionListRE.FindAllStringSubmatch(body, -1) {
			fmt.Printf("  player description: %s = %s\n", m[1], strings.TrimSpace(m[2]))
			fact("Older-player check: %s = %s", m[1], strings.TrimSpace(m[2]))
		}
	}

	first := oldPlayerPhase("1. player at its normal screen")

	fmt.Println("\nNow on the PLAYER: open its settings and find  'BD Remote Device Registration'")
	fmt.Println("(your manual lists it; it is usually under the network or system settings).")
	fmt.Println("Open it and start the registration, so the player shows it is waiting for a device.")
	screen := ask("Describe in a few words what the player's screen says (or type 'none' if you cannot find it): ", "")
	var second []string
	if strings.ToLower(strings.TrimSpace(screen)) != "none" {
		pause("When the player is waiting, press Enter here and keep that screen open until this finishes.")
		second = oldPlayerPhase("2. with the registration screen open")
	}
	tv := ask("\nDid anything appear on the TV during this (a PIN, a message, a device list)? One line: ", "")

	fact("Older-player check: registration screen says: %s", screen)
	fact("Older-player check: TV showed: %s", tv)
	fact("Older-player check, normal screen: %d answers were not 403 %v", len(first), first)
	fact("Older-player check, registration screen open: %d answers were not 403 %v", len(second), second)
	fmt.Println("\nDone. If any line above is marked 'not 403', that is the important part.")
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
	runOldPlayerCheck()
	save()
}
