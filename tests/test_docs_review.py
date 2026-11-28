"""The guide's text after the 2026-11-28 review (each check failed before the fix)."""

from __future__ import annotations

from conftest import ROOT

DOC = (ROOT / "docs" / "windows.md").read_text(encoding="utf-8")
FRONT = (ROOT / "frontdesk" / "front.sh").read_text(encoding="utf-8")
GUIDE = (ROOT / "gadget" / "guide.md").read_text(encoding="utf-8")


def section(start: str, end: str) -> str:
    return DOC[DOC.index(start):DOC.index(end)]


def test_allowed_tools_guidance_is_in_this_guide():
    usage = section("## 6. ふだんの使い方", "## 7. うまくいかないとき")
    assert "SSH 版" not in usage
    for word in ("echo", "printenv", "set", "env", "cat", "type", "Get-Content", "date", "CLAUDE_CODE_OAUTH_TOKEN",
                 ".musegadget"):
        assert word in usage, word


def test_the_token_is_typed_without_showing_it():
    assert "cat > ~/frontdesk/claude-token" not in DOC
    assert 'read -rs t; printf %s "$t" > ~/frontdesk/claude-token; unset t' in DOC


def test_zip_double_folder_is_explained():
    assert "muse-gadget-guide-main" in section("#### (1) このリポジトリを PC に置く", "#### (2) front.sh を置く")


def test_where_the_rules_go_in_the_muse_app_is_marked_unconfirmed():
    assert "未確認" in section("## 4. Muse に渡す決まり", "```\nPC の Claude Code への頼み方")


def test_no_firmware_from_other_people():
    assert "持っている人から受け取る" not in DOC


def test_auto_restart_is_stated_honestly():
    part = section("### 3-8. サインインしたら自動で動くようにする", "### 3-9.")
    assert "止まっても 1 分後に自動で動き直します" not in part
    assert "RestartCount" in part or "999" in part
    assert "未確認" in part


def test_wifi_step_names_its_source():
    wifi = next(line for line in section("### 3-7. Muse アプリと組み合わせる", "### 3-8.").splitlines()
                if "Wi-Fi" in line)
    assert "上流の SDK の説明" in wifi or "未確認" in wifi


def test_config_json_warns_about_notepad():
    usage = section("## 6. ふだんの使い方", "## 7. うまくいかないとき")
    assert ".txt" in usage and "BOM" in usage


def test_a_restore_point_comes_before_zadig():
    part = section("#### (3) ドライバーを WinUSB に替える（Zadig）", "#### (4) この間の注意")
    assert "復元ポイント" in part and part.index("復元ポイント") < part.index("Zadig を、公式")


def test_pc_name_opt_in_is_documented():
    assert "show_pc_name" in DOC


def test_front_sh_comments_are_neutral():
    assert "手順書 3-6" not in FRONT
    assert "SSH で届いた" not in FRONT
    assert "（Muse が SSH で呼ぶ）" not in FRONT
    assert "--gate" in FRONT


def test_guide_says_claude_code_works_inside_work():
    assert "It does not run arbitrary commands or\nread/write files." not in GUIDE
    assert "work" in GUIDE.split("## status")[0]
