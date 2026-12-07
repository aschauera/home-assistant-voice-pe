from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
CONFIG = (ROOT / "home-assistant-voice.yaml").read_text(encoding="utf-8")
DOC = (ROOT / "docs/dialogmodus.md").read_text(encoding="utf-8")


class CustomFirmwareContractTest(unittest.TestCase):
    def test_release_only_standard_firmware_build_is_pinned(self) -> None:
        self.assertIn("min_version: 2026.10.0", CONFIG)
        self.assertFalse((ROOT / ".github/workflows/build.yml").exists())
        workflow = (ROOT / ".github/workflows/release-sources.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("release:\n    types: [published]", workflow)
        self.assertNotIn("workflow_dispatch:", workflow)
        self.assertNotIn("pull_request:", workflow)
        self.assertNotIn("push:", workflow)
        self.assertIn("files: home-assistant-voice.factory.yaml", workflow)
        self.assertNotIn("files: |", workflow)
        self.assertNotIn("home-assistant-voice.8mb.yaml", workflow)
        self.assertIn(
            "esphome-version: ${{ needs.package-sources.outputs.esphome-version }}",
            workflow,
        )
        self.assertIn('test "$commit" = "$GITHUB_SHA"', workflow)
        self.assertIn("contents: write", workflow)
        self.assertEqual(1, workflow.count("contents: write"))
        self.assertNotIn("--clobber", workflow)
        self.assertIn("esphome/workflows/.github/workflows/build.yml@", workflow)
        self.assertNotIn("esphome upload", workflow)

    def test_release_packager_emits_yaml_source_bundle_and_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            output = Path(temporary_directory)
            subprocess.run(
                [
                    "python3",
                    str(ROOT / "scripts/package_firmware_release.py"),
                    "--tag",
                    "v1.4.5-dev",
                    "--commit",
                    "0" * 40,
                    "--output",
                    str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            metadata = json.loads(
                (output / "firmware-release.json").read_text(encoding="utf-8")
            )
            self.assertEqual("2026.10.0", metadata["esphome_version"])
            self.assertEqual("v1.4.5-dev", metadata["tag"])
            self.assertEqual("1.4.5-dev", metadata["project_version"])
            for name in (
                "home-assistant-voice.yaml",
                "home-assistant-voice.factory.yaml",
                "SHA256SUMS.txt",
            ):
                self.assertTrue((output / name).is_file(), name)
            self.assertFalse((output / "home-assistant-voice.8mb.yaml").exists())
            archive = output / metadata["source_archive"]
            with tarfile.open(archive, "r:gz") as bundle:
                members = set(bundle.getnames())
            self.assertIn("home-assistant-voice.factory.yaml", members)
            self.assertIn("custom_components/voice_assistant/voice_assistant.cpp", members)
            self.assertIn("sounds/remote_ack_einen_moment.mp3", members)
            self.assertIn("sounds/dialog_idle_timeout.wav", members)

    def test_dialog_safety_contract(self) -> None:
        for expected in (
            "id: dialog_session_active",
            "id: dialog_session_timeout",
            "id: dialog_idle_timeout",
            "delay: 10min",
            "id: dialog_idle_timeout_seconds",
            "id(dialog_turn_count) >= 20",
            "voice_assistant.start_continuous:",
            "Ignoring wake word during active dialog (barge-in disabled)",
        ):
            self.assertIn(expected, CONFIG)

    def test_follow_up_marker_is_scoped_to_a_processing_turn(self) -> None:
        sensor = CONFIG.split("    id: dialog_turn_marker\n", 1)[1].split(
            "\nsensor:\n", 1
        )[0]
        self.assertIn("name: Dialog turn marker", sensor)
        self.assertIn("update_interval: never", sensor)
        start = CONFIG.split("  - id: start_dialog_session\n", 1)[1].split(
            "\n  - id: ", 1
        )[0]
        self.assertIn("id(dialog_session_generation)++", start)
        self.assertIn("id(dialog_turn_count) = 0", start)
        self.assertEqual(4, start.count("random_uint32()"))
        for section in (
            start,
            CONFIG.split("  - id: end_dialog_session\n", 1)[1].split("\n  - id: ", 1)[0],
            CONFIG.split("  - id: fail_dialog_session\n", 1)[1].split("\n  - id: ", 1)[0],
            CONFIG.split("  on_start:\n", 1)[1].split("  on_idle:", 1)[0],
            CONFIG.split("  on_end:\n", 1)[1].split("  on_timer_finished:", 1)[0],
        ):
            self.assertIn('id(dialog_turn_marker).publish_state("0")', section)
        vad = CONFIG.split("  on_stt_vad_end:\n", 1)[1].split("  on_stt_end:", 1)[0]
        self.assertIn("lambda: return id(dialog_session_active);", vad)
        self.assertLess(vad.index("id(dialog_turn_count)++"), vad.index('\"v1/\"'))
        self.assertIn("id(dialog_session_generation) != 4294967295U", vad)
        self.assertIn("std::to_string(id(dialog_turn_count))", vad)
        self.assertIn("id(dialog_session_nonce)", vad)

    def test_discard_action_guard_and_silent_end(self) -> None:
        action = CONFIG.split("    - action: dialog_discard_follow_up\n", 1)[1].split(
            "  on_client_connected:", 1
        )[0]
        guard = action.split("lambda: |-\n", 1)[1].split("            then:", 1)[0]
        expression = " ".join(line.strip() for line in guard.splitlines())
        self.assertTrue(expression.startswith("return ") and expression.endswith(";"))
        expression = expression[7:-1]
        substitutions = {
            "id(dialog_session_active)": "active",
            "id(dialog_turn_count)": "index",
            "id(dialog_session_generation)": "generation",
            "id(dialog_session_nonce)": "nonce",
            "id(dialog_turn_marker).state": "current",
            "std::to_string(generation)": "str(generation)",
            "std::to_string(index)": "str(index)",
            "4294967295U": "4294967295",
            "&&": " and ",
        }
        for source, target in substitutions.items():
            expression = expression.replace(source, target)
        nonce = "1-2-3-4"
        marker = f"v1/{nonce}/1/2"
        cases = (
            (True, 1, 1, nonce, f"v1/{nonce}/1/1", f"v1/{nonce}/1/1", False),
            (True, 2, 1, nonce, marker, marker, True),
            (True, 3, 1, nonce, f"v1/{nonce}/1/3", f"v1/{nonce}/1/3", True),
            (False, 2, 1, nonce, marker, marker, False),
            (False, 0, 1, nonce, "0", marker, False),
            (True, 2, 1, nonce, marker, "wrong", False),
            (True, 2, 2, nonce, f"v1/{nonce}/2/2", marker, False),
            (True, 2, 1, "new", "v1/new/1/2", marker, False),
            (True, 2, 4294967295, nonce, marker, marker, False),
            (True, 255, 1, nonce, marker, marker, False),
            (True, 2, 1, nonce, "0", marker, False),
        )
        for active, index, generation, nonce, current, marker, expected in cases:
            with self.subTest(active=active, index=index, current=current, marker=marker):
                actual = eval(expression, {"__builtins__": {}, "str": str}, locals())
                self.assertEqual(expected, actual)
        self.assertIn("id: end_dialog_session", action)
        self.assertIn("idle_timeout: false", action)
        end = CONFIG.split("  - id: end_dialog_session\n", 1)[1].split("\n  - id: ", 1)[0]
        self.assertLess(end.index("id(dialog_session_active) = false"), end.index(
            "- voice_assistant.stop:"
        ))
        self.assertIn('id(dialog_turn_marker).publish_state("0")', end)
        self.assertLess(action.index("idle_timeout: false"), action.index(
            "id(dialog_discard_result).publish_state(marker)"
        ))

    def test_marker_and_result_reset_at_boundaries(self) -> None:
        boundaries = (
            CONFIG.split("  on_boot:\n", 1)[1].split("\nesp32:", 1)[0],
            *(CONFIG.split(f"  - id: {script}\n", 1)[1].split("\n  - id: ", 1)[0]
              for script in ("start_dialog_session", "end_dialog_session", "fail_dialog_session")),
            CONFIG.split("voice_assistant:\n  id: va\n", 1)[1].split("  on_error:", 1)[0].split(
                "  on_client_disconnected:", 1
            )[1],
            *(CONFIG.split(f"  {event}:\n", 1)[1].split(f"  {next_event}:", 1)[0]
              for event, next_event in (("on_error", "on_start"), ("on_start", "on_idle"),
                                        ("on_end", "on_timer_finished"))),
        )
        for boundary in boundaries:
            for sensor in ("dialog_turn_marker", "dialog_discard_result"):
                self.assertIn(f'id({sensor}).publish_state("0")', boundary)

    def test_existing_pipeline_events_do_not_prove_turn_and_transcript_binding(self) -> None:
        component = (ROOT / "custom_components/voice_assistant/voice_assistant.cpp").read_text(
            encoding="utf-8"
        )
        start = component.split("case api::enums::VOICE_ASSISTANT_RUN_START:", 1)[1].split(
            "case api::enums::VOICE_ASSISTANT_WAKE_WORD_START:", 1
        )[0]
        stt = component.split("case api::enums::VOICE_ASSISTANT_STT_END:", 1)[1].split(
            "case api::enums::VOICE_ASSISTANT_INTENT_START:", 1
        )[0]
        self.assertNotIn("run_id", start)
        self.assertIn('arg.name == "text"', stt)
        self.assertIn("text.resize(497)", stt)
        self.assertNotIn("run_id", stt)

    def test_best_effort_limitations_and_default_are_documented(self) -> None:
        for expected in (
            "Best-Effort",
            "followUpFilter: off",
            "Pipeline-Run-ID",
            "verspätet",
            "Hardwarevalidierung",
        ):
            self.assertIn(expected, DOC)

    def test_idle_timeout_is_rearmed_and_stopped_once_on_every_exit_path(self) -> None:
        self.assertEqual(CONFIG.count("- script.execute: dialog_idle_timeout"), 2)
        for event, next_event, state in (
            ("on_idle", "on_listening", "follow_up"),
            ("on_listening", "on_stt_vad_start", "waiting"),
        ):
            section = CONFIG.split(f"  {event}:\n", 1)[1].split(
                f"  {next_event}:", 1
            )[0]
            self.assertIn("lambda: return id(dialog_session_active);", section)
            self.assertLess(section.index(f'state: "{state}"'), section.index(
                "- script.execute: dialog_idle_timeout"
            ))
        vad_start = CONFIG.split("  on_stt_vad_start:\n", 1)[1].split(
            "  on_stt_vad_end:", 1
        )[0]
        self.assertTrue(vad_start.lstrip().startswith("- script.stop: dialog_idle_timeout"))
        for script_id in ("end_dialog_session", "fail_dialog_session"):
            script = CONFIG.split(f"  - id: {script_id}\n", 1)[1].split(
                "\n  - id: ", 1
            )[0]
            self.assertEqual(script.count("- script.stop: dialog_idle_timeout"), 1)
            self.assertEqual(script.count("- script.stop: dialog_session_timeout"), 1)
        end_after_response = CONFIG.split(
            "  - id: dialog_end_after_response\n", 1
        )[1].split("\n  - id: ", 1)[0]
        self.assertIn("id: end_dialog_session", end_after_response)
        self.assertIn("idle_timeout: false", end_after_response)
        session_timeout = CONFIG.split(
            "  - id: dialog_session_timeout\n", 1
        )[1].split("\n  - id: ", 1)[0]
        self.assertIn("id: end_dialog_session", session_timeout)
        self.assertIn("idle_timeout: false", session_timeout)

    def test_idle_timeout_number_is_persistent_and_used_in_seconds(self) -> None:
        number = CONFIG.split("number:\n", 1)[1].split("\nswitch:\n", 1)[0]
        for expected in (
            "- platform: template",
            "id: dialog_idle_timeout_seconds",
            "name: Dialog idle timeout",
            'unit_of_measurement: "s"',
            "entity_category: config",
            "min_value: 2",
            "max_value: 30",
            "step: 1",
            "initial_value: 5",
            "optimistic: true",
            "restore_value: true",
        ):
            self.assertIn(expected, number)
        timeout = CONFIG.split("  - id: dialog_idle_timeout\n", 1)[1].split(
            "\n  - id: ", 1
        )[0]
        self.assertIn(
            "- delay: !lambda return (uint32_t) (id(dialog_idle_timeout_seconds).state * 1000);",
            timeout,
        )
        self.assertIn("mode: restart", timeout)
        self.assertIn("lambda: return id(dialog_session_active);", timeout)

    def test_idle_timeout_tone_is_local_and_timeout_only(self) -> None:
        timeout = CONFIG.split("  - id: dialog_idle_timeout\n", 1)[1].split(
            "\n  - id: ", 1
        )[0]
        self.assertIn("idle_timeout: true", timeout)

        end_session = CONFIG.split("  - id: end_dialog_session\n", 1)[1].split(
            "\n  - id: ", 1
        )[0]
        self.assertLess(
            end_session.index("- voice_assistant.stop:"),
            end_session.index('sound_file: "dialog_idle_timeout_sound"'),
        )
        self.assertLess(
            end_session.index('sound_file: "dialog_idle_timeout_sound"'),
            end_session.index("state: 7"),
        )
        self.assertIn("timeout: 1s", end_session)
        self.assertEqual(CONFIG.count("idle_timeout: true"), 1)
        self.assertEqual(CONFIG.count("idle_timeout: false"), 9)

        failure = CONFIG.split("  - id: fail_dialog_session\n", 1)[1].split(
            "\n  - id: ", 1
        )[0]
        self.assertNotIn("dialog_idle_timeout_sound", failure)
        sound = ROOT / "sounds/dialog_idle_timeout.wav"
        self.assertTrue(sound.is_file())
        with wave.open(str(sound), "rb") as audio:
            self.assertEqual(1, audio.getnchannels())
            self.assertEqual(2, audio.getsampwidth())
            self.assertEqual(48_000, audio.getframerate())
            self.assertLessEqual(audio.getnframes() / audio.getframerate(), 0.5)
        self.assertIn(
            "file: ${dialog_idle_timeout_sound_file}",
            CONFIG,
        )

    def test_stt_exit_phrases_are_normalized_exact_matches(self) -> None:
        stt_end = CONFIG.split("  on_stt_end:\n", 1)[1].split(
            "  on_intent_progress:", 1
        )[0]
        for phrase in (
            "stop",
            "stopp",
            "tschüss",
            "tschüs",
            "ciao",
            "bye",
            "goodbye",
            "auf wiedersehen",
            "dialog beenden",
        ):
            self.assertIn(f'normalized == "{phrase}"', stt_end)
        self.assertIn("std::isspace", stt_end)
        self.assertIn("std::ispunct", stt_end)
        self.assertIn("std::tolower", stt_end)
        self.assertIn('normalized.append("\\xC3\\xBC")', stt_end)
        self.assertNotIn("normalized.find", stt_end)

    def test_dialog_led_feedback_is_simplified(self) -> None:
        for expected in (
            "case 1:  // processing: slow amber breathing",
            "case 2:  // remote acknowledgement keeps the processing animation",
            "case 3: {  // replying: faster amber breathing",
            "case 4: {  // wake-free follow-up: violet breathing ring",
            "case 5:  // session opened: short green confirmation",
            "case 6:  // error: red flash",
            "case 7:  // normal session end: one orange blink",
            "state: 7",
        ):
            self.assertIn(expected, CONFIG)
        remote_ack = CONFIG.split("- id: play_dialog_remote_ack", 1)[1].split(
            "- id: control_leds", 1
        )[0]
        self.assertNotIn("set_nanobot_led_state", remote_ack)

    def test_nanobot_processing_state_uses_slow_amber_status_effect(self) -> None:
        controller = CONFIG.split(
            "  - id: control_leds_nanobot_state\n", 1
        )[1].split("\n  - id: ", 1)[0]
        self.assertIn('effect: "Nanobot Status"', controller)
        self.assertNotIn("Thinking Progress", controller)

    def test_wifi_audio_and_development_version_contract(self) -> None:
        self.assertIn("power_save_mode: none", CONFIG)
        self.assertIn("name: Wi-Fi RSSI", CONFIG)
        self.assertIn("entity_category: diagnostic", CONFIG)
        self.assertIn("buffer_duration: 300ms", CONFIG)
        for name in ("home-assistant-voice.factory.yaml", "home-assistant-voice.8mb.yaml"):
            self.assertIn("version: 1.4.5-dev", (ROOT / name).read_text(encoding="utf-8"))
        for name in ("AGENTS.md", "README.md", "docs/release-pairing.md", "docs/ota-flashing.md"):
            self.assertIn("1.4.4", (ROOT / name).read_text(encoding="utf-8"))
            self.assertIn("v1.4.4", (ROOT / name).read_text(encoding="utf-8"))

    def test_dialog_led_and_diagnostic_states_are_documented(self) -> None:
        for state in (
            "sleeping",
            "activating",
            "waiting",
            "listening",
            "processing",
            "remote_ack",
            "replying",
            "follow_up",
            "ending",
            "error",
        ):
            self.assertIn(state, DOC)

    def test_all_embedded_sounds_are_release_local(self) -> None:
        self.assertNotIn("raw/dev/sounds/", CONFIG)
        sound_substitutions = [
            line.strip()
            for line in CONFIG.splitlines()
            if line.strip().endswith((".mp3", ".flac")) and "_sound_file:" in line
        ]
        self.assertGreaterEqual(len(sound_substitutions), 17)
        for line in sound_substitutions:
            self.assertIn(": sounds/", line)

    def test_local_deployment_requires_explicit_flash_safety_inputs(self) -> None:
        deployment = (ROOT / "scripts/deploy_firmware_release.py").read_text(
            encoding="utf-8"
        )
        for expected in (
            'FLASH_CONFIRMATION = "FLASH-KITCHEN-VOICE-PE"',
            'parser.add_argument("--flash", action="store_true"',
            'parser.add_argument("--device"',
            '"--rollback-ota"',
            '"upload"',
            '"--ota-platform"',
            '"standard-16mb"',
        ):
            self.assertIn(expected, deployment)
        self.assertNotIn('"compile"', deployment)
        self.assertNotIn('"--variant"', deployment)

    def test_remote_ack_is_local_and_guarded(self) -> None:
        sound = ROOT / "sounds/remote_ack_einen_moment.mp3"
        self.assertTrue(sound.is_file())
        self.assertGreater(sound.stat().st_size, 1_000)
        self.assertIn("action: dialog_remote_ack", CONFIG)
        self.assertIn("id(dialog_session_active)", CONFIG)
        self.assertIn('sound_file: "remote_ack_einen_moment"', CONFIG)

    def test_assist_tts_sets_player_volume_before_playback(self) -> None:
        component = (ROOT / "custom_components/voice_assistant/voice_assistant.cpp").read_text(
            encoding="utf-8"
        )
        streaming = component.split("case api::enums::VOICE_ASSISTANT_INTENT_PROGRESS:", 1)[
            1
        ].split("case api::enums::VOICE_ASSISTANT_INTENT_END:", 1)[0]
        non_streaming = component.split("case api::enums::VOICE_ASSISTANT_TTS_END:", 1)[
            1
        ].split("case api::enums::VOICE_ASSISTANT_RUN_END:", 1)[0]
        for event, url in ((streaming, "this->tts_response_url_"), (non_streaming, "url")):
            volume = "this->media_player_->make_call().set_volume(1.0f).perform();"
            play = f"this->media_player_->make_call().set_media_url({url}).set_announcement(true).perform();"
            self.assertEqual(event.count(volume), 1)
            self.assertEqual(event.count(play), 1)
            self.assertLess(event.index(volume), event.index(play))
            self.assertIn("if (this->media_player_->volume != 1.0f)", event)
        self.assertIn("!this->started_streaming_tts_", non_streaming)
        self.assertEqual(component.count("set_volume(1.0f)"), 2)
        self.assertIn("volume_max: 0.85", CONFIG)

    def test_vendored_cpp_matches_reviewed_snapshot(self) -> None:
        expected = {
            "voice_assistant.cpp": "fd93d3b5536d68a9fdc970b1238a514c0fd6eea23733d0a961b84ac36f03253a",
            "voice_assistant.h": "3712f58b5cb4bcd969026a722b13887273bec4bd24de1072b1f411ef5af4573a",
        }
        component = ROOT / "custom_components/voice_assistant"
        for name, digest in expected.items():
            actual = hashlib.sha256((component / name).read_bytes()).hexdigest()
            self.assertEqual(digest, actual, name)


if __name__ == "__main__":
    unittest.main()
