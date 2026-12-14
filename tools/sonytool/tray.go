package main

// tray: can the tray position (open / closed / moving) be read? Sends Eject itself and records getStatus and
// getContentInformation once a second around it, printing every change, so any field that follows the tray shows up.
// Saves a file to Downloads. Run from the shell:  tray

import (
	"fmt"
	"strings"
	"time"
)

// watchPhase polls both status calls every second for the given time and prints the first answer and every change.
func watchPhase(label string, seconds int) {
	fmt.Printf("\n  --- %s (watching %d s, only changes are printed)\n", label, seconds)
	last := map[string]string{}
	for i := 0; i <= seconds; i++ {
		for _, p := range []string{"/getStatus", "/getContentInformation"} {
			code, body, err := cersGet(p, true)
			cur := fmt.Sprintf("HTTP %d %s", code, clip(strings.Join(strings.Fields(body), " "), 4000))
			if err != nil {
				cur = "error: " + err.Error()
			}
			if cur != last[p] {
				fmt.Printf("    [%s] %s  %s\n", time.Now().Format("15:04:05"), p, cur)
				last[p] = cur
			}
		}
		time.Sleep(1 * time.Second)
	}
}

func cmdTray(_ []string) {
	if !needHost() {
		return
	}
	if cfg.PIN == "" {
		fmt.Println("Not paired yet. Run:  pair   then:  pair <pin>   and then run tray again.")
		return
	}
	save, finish, _, ok := beginCapture("sony-bluray-tray-")
	if !ok {
		return
	}
	defer finish()

	fmt.Println("##### Tray test   tool version", toolVersion, "  ", time.Now().Format(time.RFC3339))
	fmt.Println("host:", cfg.Host)
	fmt.Println("This presses EJECT on the player for you (it opens and closes the tray) and records what the player reports.")
	fmt.Println("Keep the TV on, stay near the player and WATCH the tray. Nothing is changed or saved on the player.")
	if !askYN("Ready? ", true) {
		return
	}

	run := func(title string) {
		fmt.Println("\n=== " + title)
		watchPhase("tray CLOSED, before", 4)
		fmt.Println("\n  Sending EJECT now. Watch the tray.")
		sendCode("Eject")
		watchPhase("tray opening and open", 20)
		fmt.Println("\n  The tray should now be fully OPEN.")
		state := ask("  Is it open now? (open / still moving / closed): ", "")
		fmt.Println("  You said:", state)
		fmt.Println("\n  Sending EJECT again to close it.")
		sendCode("Eject")
		watchPhase("tray closing and closed", 20)
		state = ask("  Is it closed now? (closed / still moving / open): ", "")
		fmt.Println("  You said:", state)
		save()
	}

	fmt.Println("\n--- STEP 1: take any disc OUT of the player, close the tray, and go to the HOME screen.")
	pause("Do it, then")
	run("TEST 1: empty tray")

	if askYN("\nRepeat with a disc inside? (put a disc in, close the tray, wait for it to load, leave the player on the HOME screen) [Y/n] ", true) {
		pause("Do it, then")
		run("TEST 2: tray with a disc")
	}
	fmt.Println("\n##### end of tray test")
}
