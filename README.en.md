# Connecting Muse and Claude Code (Gadget edition)

[日本語](README.md)

## Overview

A setup guide and code that connect the Muse phone app to Claude Code running on your own PC. The PC is registered as a Muse "gadget" (a device that connects to Muse), so you can ask Claude Code to do work from the Muse chat and get the result back in the chat. Supports Windows 11 and macOS (Apple silicon).

> **Unofficial.** Made by an individual. Not affiliated with, made by, or endorsed by Meta (Muse), Anthropic (Claude), or any other company named here.
> For personal, non-commercial use. Read the Muse Gadget SDK Token Terms (https://gadgets.muse.ai/sdk-terms) before use.

## How it fits together

```
You ⇄ Muse (phone app)
          │  over the internet (Muse's official gadget mechanism)
          ▼
      Gadget on the PC (resident program)
          │  passes your request through unchanged
          ▼
      Front desk (front.sh) → worker → Claude Code does the work
          │  result is saved to a file
          ▼
      The gadget fetches the result and Muse replies to you
```

## Requirements

- A PC that can stay on (Windows 11, or a Mac with Apple silicon on macOS 13 or later)
- A phone with the Muse app and a Muse account
- A paid Claude plan (needed for Claude Code)
- One USB Bluetooth adapter (tested: TP-Link UB500; used only for the first pairing with the phone)

## Setup

### Recommended: let your AI agent install it

Give Claude Code on the PC the sentence below. It follows [AGENTS.md](AGENTS.md) (installation instructions for AI agents, in Japanese) and asks you only for the steps a human must do, for example phone taps, creating and entering tokens, approving admin prompts, and choosing the device in Zadig (full list: "人の作業" in AGENTS.md).

```
Clone https://github.com/rehikaru/muse-gadget-guide into ~/muse-gadget and follow its AGENTS.md to turn this PC into a Muse gadget. Ask me for each step that needs a human, one at a time.
```

- You need Claude Code installed and signed in first (step 1; on Windows this includes Git for Windows).
- Never paste tokens into the chat. Run the command the agent gives you in your own terminal; the input is hidden.

### Steps (same for manual setup)

| # | Task | Windows chapter | Mac chapter |
|---|---|---|---|
| 1 | Install Claude Code (and Git for Windows on Windows) | 3-2 | 3-2 |
| 2 | Turn on Developer mode in the Muse app and create an SDK token | 3-3 | 3-3 |
| 3 | Place the front desk (front.sh) and start the worker | 3-4 | 3-4, 3-6 |
| 4 | Install the gadget | 3-5 | 3-5 |
| 5 | Prepare the USB Bluetooth adapter | 3-6 | 3-7 |
| 6 | Pair with the Muse app | 3-7 | 3-8 |
| 7 | Start automatically at sign-in | 3-8 | 3-9 |
| 8 | Round-trip test | 3-9 | 3-10 |
| 9 | Give Muse its operating rules | ch. 4 | ch. 4 |

- Detailed guides (Japanese): [docs/windows.md](docs/windows.md), [docs/macos.md](docs/macos.md)
- Move on only after each step's check ("確かめ") passes.
- Done when: asking Muse "use pc.ask to run the date command on the PC and answer in one line" returns the PC's time in the chat.

## Notes

- Muse can call only four fixed commands on the PC (ask, get result, job status, PC health). It cannot run arbitrary commands.
- Claude Code can read and write only one work folder.
- Tested so far: on Windows, an earlier form of this repository (with a different front desk) paired with the real Muse app and completed round trips. This repository as published has not yet been run end to end with the real Muse app and a USB Bluetooth adapter (see chapter 10 of each guide). The macOS edition has not been run on a real Mac. Intel Macs are not supported.
- Data flow: your requests and results pass through Muse (a Meta service); requests are handled by Claude Code on your PC, which uses Anthropic's service. If anyone else will use the gadget with their Muse account, explain this flow to them first (Gadget SDK Token Terms §3).
- SDK tokens (`mgst_…`) and Claude Code tokens (`sk-ant-…`) are like passwords. Never paste them into a chat or commit them. None are included here. Create your own SDK token at gadgets.muse.ai; do not borrow, buy, or share tokens.
- Pair the phone and the PC on a trusted network, such as your home network.
- Gadget SDK tokens are not a supported product and Meta may withdraw them at any time (Terms §5, §6).
- The Windows guide replaces the driver of the USB Bluetooth adapter. **Choosing the wrong device makes that device unusable.** Do not skip the device ID check (an undo procedure is included).

## Developer details

The repository layout, how to run the tests, and the per-OS implementation notes are in [README.md](README.md) (Japanese). In short: `vendor/musegadget/` is an unmodified copy of Meta's Gadget SDK Python package, the Bluetooth firmware is not bundled (scripts download it from the official source), and tests run with `pytest` and `tests/run-tests.sh`.

## License

- This repository: Apache License 2.0 (`LICENSE`)
- `vendor/musegadget/`: Muse Gadget SDK, Copyright (c) Meta Platforms, Inc. and affiliates, Apache License 2.0 (`vendor/LICENSE`). Changes and replacements are listed in `NOTICE` and at the top of each changed file.
- `frontdesk/front.sh` and its tests: MIT License (`frontdesk/LICENSE-MIT`)
- Installed packages (PyPI) and firmware (linux-firmware) follow their own licenses.
