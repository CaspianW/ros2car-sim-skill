"""Offline unit tests for scripts/car_ctl.py (pure Python stdlib + mock HTTPServer)."""

import ast
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
CAR_CTL = REPO_ROOT / "scripts" / "car_ctl.py"
SKILL_MD = REPO_ROOT / "SKILL.md"

FAKE_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc```\x00\x00\x00\x04\x00\x01\xf6\x178U"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)

FORBIDDEN_LEAK_TOKENS = (
    "blocks",
    "targets",
    "odom",
    "attached_block",
    "vacuum_sealed",
    "cup_observation",
    "perceive_cup",
    "scene_config",
)


class _MockSimServer:
    def __init__(self, *, support_agent_obs=True):
        self.support_agent_obs = support_agent_obs
        self.requests = []
        self.arm_xyz = [250.0, 0.0, 110.0]
        self.arm_actual_xyz = None
        self.pump_on = False
        self.sim_time_s = 1.25
        self.action_count = 3
        self.total_calls = 4
        self.include_total_calls = True
        self.ultrasonic_m = 0.42
        self.terminated = False
        self.failed_reason = None
        self._server = None
        self._thread = None

    def start(self):
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt, *_args):
                pass

            def _send_json(self, code, obj):
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                path = urlparse(self.path).path
                parent.requests.append(("GET", path, None))
                if path == "/api/health":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "version": "sim-test",
                            "fps": 30.0,
                            "preset": "bench_l1_arm_pick",
                            "seed": 42,
                        },
                    )
                    return
                if path == "/api/frame.png":
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(FAKE_PNG)))
                    self.end_headers()
                    self.wfile.write(FAKE_PNG)
                    return
                if path == "/api/agent/observation":
                    if parent.terminated:
                        self._send_json(
                            409,
                            {
                                "ok": False,
                                "terminated": True,
                                "failed_reason": parent.failed_reason,
                                "strict_score": 0,
                                "spl_score": 0.0,
                            },
                        )
                        return
                    if not parent.support_agent_obs:
                        self._send_json(404, {"ok": False, "error": "not found"})
                        return
                    # Intentionally inject forbidden fields to prove client-side whitelist strips them
                    actual = list(parent.arm_actual_xyz) if parent.arm_actual_xyz is not None else list(parent.arm_xyz)
                    obs_payload = {
                        "arm_cmd_xyz": list(parent.arm_xyz),
                        "arm_actual_xyz": actual,
                        "pump_on": parent.pump_on,
                        "ultrasonic_m": parent.ultrasonic_m,
                        "sim_time_s": parent.sim_time_s,
                        "action_count": parent.action_count,
                        "stalled": False,
                        "vacuum_sealed": True,
                        "attached_block": "red_block",
                        "blocks": [{"name": "red_block", "xyz": [0.25, 0.0, 0.02]}],
                        "targets": [{"name": "green_bowl", "xyz": [0.28, -0.1, 0.0]}],
                        "odom": {"x": 0.1, "y": 0.0, "yaw": 0.0},
                        "cup_observation": {"mouth_px": [320, 240]},
                        "perceive_cup": {"status": "OK"},
                    }
                    if parent.include_total_calls:
                        obs_payload["total_calls"] = parent.total_calls
                        obs_payload["max_calls"] = 24
                        obs_payload["remaining_calls"] = max(0, 24 - parent.total_calls)
                        obs_payload["wall_time_s"] = 12.5
                        obs_payload["max_wall_s"] = 480.0
                        obs_payload["remaining_wall_s"] = 467.5
                    self._send_json(200, obs_payload)
                    return
                if path == "/api/state":
                    self._send_json(
                        200,
                        {
                            "arm_actual_xyz": list(parent.arm_xyz),
                            "pump_on": parent.pump_on,
                            "ultrasonic_m": parent.ultrasonic_m,
                            "sim_time_s": parent.sim_time_s,
                            "action_count": parent.action_count,
                            "stalled": True,
                            "blocks": [{"name": "red_block", "xyz": [0.25, 0.0, 0.02]}],
                            "odom": {"x": 0.1, "y": 0.0, "yaw": 0.0},
                            "attached_block": "red_block",
                            "vacuum_sealed": True,
                            "cup_observation": {"mouth_px": [320, 240]},
                            "perceive_cup": {"status": "OK"},
                            "scene_config": {"preset": "bench_l1_arm_pick"},
                        },
                    )
                    return
                self._send_json(404, {"ok": False, "error": f"unknown {path}"})

            def do_POST(self):
                path = urlparse(self.path).path
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                parent.requests.append(("POST", path, body))
                if path == "/api/arm_position":
                    if parent.terminated:
                        self._send_json(
                            409,
                            {
                                "ok": False,
                                "terminated": True,
                                "failed_reason": parent.failed_reason,
                                "strict_score": 0,
                                "spl_score": 0.0,
                            },
                        )
                        return
                    parent.arm_xyz = [float(body["x"]), float(body["y"]), float(body["z"])]
                    parent.action_count += 1
                    actual = list(parent.arm_actual_xyz) if parent.arm_actual_xyz is not None else list(parent.arm_xyz)
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "arrived": True,
                            "stalled": False,
                            "stall_reason": None,
                            "arm_cmd_xyz": list(parent.arm_xyz),
                            "arm_actual_xyz": actual,
                            "attached_block": "red_block",
                            "total_calls": parent.total_calls,
                            "max_calls": 24,
                            "remaining_calls": max(0, 24 - parent.total_calls),
                            "wall_time_s": 12.5,
                            "max_wall_s": 480.0,
                            "remaining_wall_s": 467.5,
                        },
                    )
                    return
                if path == "/api/cmd_vel":
                    if parent.terminated and (abs(float(body.get("vx", 0.0))) > 1e-6 or abs(float(body.get("wz", 0.0))) > 1e-6):
                        self._send_json(
                            409,
                            {
                                "ok": False,
                                "terminated": True,
                                "failed_reason": parent.failed_reason,
                                "strict_score": 0,
                                "spl_score": 0.0,
                            },
                        )
                        return
                    parent.sim_time_s += float(body.get("ttl_s", 0.0))
                    if float(body.get("vx", 0.0)) > 0:
                        parent.ultrasonic_m = 0.31
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "vx": body.get("vx", 0.0),
                            "wz": body.get("wz", 0.0),
                            "ttl_s": body.get("ttl_s", 0.0),
                            "odom": {"x": 0.2, "y": 0.0, "yaw": 0.0},
                            "total_calls": parent.total_calls,
                            "max_calls": 24,
                            "remaining_calls": max(0, 24 - parent.total_calls),
                            "wall_time_s": 12.5,
                            "max_wall_s": 480.0,
                            "remaining_wall_s": 467.5,
                        },
                    )
                    return
                if path == "/api/pump":
                    if parent.terminated:
                        self._send_json(
                            409,
                            {
                                "ok": False,
                                "terminated": True,
                                "failed_reason": parent.failed_reason,
                                "strict_score": 0,
                                "spl_score": 0.0,
                            },
                        )
                        return
                    parent.pump_on = bool(body.get("on", False))
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "pump_on": parent.pump_on,
                            "attached_block": "red_block" if parent.pump_on else None,
                            "vacuum_sealed": parent.pump_on,
                            "total_calls": parent.total_calls,
                            "max_calls": 24,
                            "remaining_calls": max(0, 24 - parent.total_calls),
                            "wall_time_s": 12.5,
                            "max_wall_s": 480.0,
                            "remaining_wall_s": 467.5,
                        },
                    )
                    return
                self._send_json(404, {"ok": False, "error": f"unknown {path}"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


class CarCtlMinimalBenchmarkTests(unittest.TestCase):
    def _run_cli(self, *args, cwd=None, url=None):
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        if url is not None:
            env["ROS2CAR_SIM_URL"] = url
        return subprocess.run(
            [sys.executable, "-B", str(CAR_CTL), *args],
            cwd=str(cwd or REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )

    def test_stdlib_only_imports_and_no_cheat_or_personal_paths(self):
        src = CAR_CTL.read_text(encoding="utf-8")
        tree = ast.parse(src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])

        stdlib_names = getattr(sys, "stdlib_module_names", None)
        if stdlib_names is not None:
            non_std = sorted(imported - set(stdlib_names))
            self.assertEqual(non_std, [], f"Non-stdlib imports found: {non_std}")
        for banned in ("cv2", "numpy", "PIL", "requests"):
            self.assertNotIn(banned, imported)

        self.assertNotIn("C:\\Users\\31753", src)
        for forbidden_ep in ("/api/eval/", "/api/scene/", "/api/blocks/"):
            self.assertNotIn(forbidden_ep, src)

    def test_skill_md_length_and_minimal_layout(self):
        lines = SKILL_MD.read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(len(lines), 45)
        self.assertLessEqual(len(lines), 105, f"SKILL.md too long: {len(lines)} lines")
        self.assertTrue((REPO_ROOT / "README.md").is_file())
        self.assertTrue(CAR_CTL.is_file())
        self.assertFalse((REPO_ROOT / "references").exists())
        self.assertEqual(list((REPO_ROOT / "scripts").glob("*.sh")), [])

    def test_health_and_observe_with_agent_observation_anti_cheat(self):
        sim = _MockSimServer(support_agent_obs=True)
        url = sim.start()
        try:
            with tempfile.TemporaryDirectory(prefix="carctl-obs-") as td:
                r_h = self._run_cli("health", cwd=td, url=url)
                self.assertEqual(r_h.returncode, 0, r_h.stderr)
                dh = json.loads(r_h.stdout)
                self.assertTrue(dh["ok"])
                self.assertTrue(dh["online"])
                self.assertNotIn("preset", r_h.stdout)
                self.assertNotIn("seed", r_h.stdout)

                # Default observe saves ./sim_frames/obs_0001.png and strips forbidden fields
                sim.arm_xyz = [248.0, -5.0, 82.0]
                sim.arm_actual_xyz = [248.0, -5.0, 60.0]
                r1 = self._run_cli("observe", cwd=td, url=url)
                self.assertEqual(r1.returncode, 0, r1.stderr)
                d1 = json.loads(r1.stdout)
                self.assertEqual(
                    set(d1.keys()),
                    {
                        "ok",
                        "image_path",
                        "arm_xyz",
                        "pump_on",
                        "ultrasonic_m",
                        "sim_time_s",
                        "action_count",
                        "total_calls",
                        "max_calls",
                        "remaining_calls",
                        "wall_time_s",
                        "max_wall_s",
                        "remaining_wall_s",
                        "stalled",
                    },
                )
                self.assertEqual(d1["arm_xyz"], [248.0, -5.0, 82.0])
                self.assertEqual(d1["total_calls"], 4)
                self.assertEqual(d1["max_calls"], 24)
                self.assertEqual(d1["remaining_calls"], 20)
                self.assertEqual(d1["wall_time_s"], 12.5)
                self.assertEqual(d1["max_wall_s"], 480.0)
                self.assertEqual(d1["remaining_wall_s"], 467.5)
                self.assertTrue(Path(d1["image_path"]).is_file())
                self.assertEqual(Path(d1["image_path"]).name, "obs_0001.png")
                self.assertEqual(Path(d1["image_path"]).read_bytes(), FAKE_PNG)
                for tok in FORBIDDEN_LEAK_TOKENS:
                    self.assertNotIn(tok, r1.stdout)

                # Second observe increments to obs_0002.png; custom --out also works
                r2 = self._run_cli("observe", cwd=td, url=url)
                self.assertEqual(r2.returncode, 0, r2.stderr)
                self.assertEqual(Path(json.loads(r2.stdout)["image_path"]).name, "obs_0002.png")

                custom_out = Path(td) / "nested" / "snap.png"
                r3 = self._run_cli("observe", "--out", str(custom_out), "--url", url, cwd=td)
                self.assertEqual(r3.returncode, 0, r3.stderr)
                self.assertEqual(Path(json.loads(r3.stdout)["image_path"]).resolve(), custom_out.resolve())
                self.assertTrue(custom_out.is_file())
        finally:
            sim.stop()

    def test_observe_legacy_state_fallback_strictly_strips_ground_truth(self):
        sim = _MockSimServer(support_agent_obs=False)
        url = sim.start()
        try:
            with tempfile.TemporaryDirectory(prefix="carctl-legacy-") as td:
                r = self._run_cli("observe", cwd=td, url=url)
                self.assertEqual(r.returncode, 0, r.stderr)
                data = json.loads(r.stdout)
                self.assertTrue(data["ok"])
                self.assertEqual(data["arm_xyz"], [250.0, 0.0, 110.0])
                self.assertTrue(data["stalled"])
                for tok in FORBIDDEN_LEAK_TOKENS:
                    self.assertNotIn(tok, r.stdout)
                paths = [p for (_m, p, _b) in sim.requests]
                self.assertIn("/api/agent/observation", paths)
                self.assertIn("/api/state", paths)
        finally:
            sim.stop()

    def test_move_bounds_validation_and_negative_y_support(self):
        sim = _MockSimServer(support_agent_obs=True)
        url = sim.start()
        try:
            # Valid move with negative Y (without needing '--'), preferring arm_cmd_xyz
            sim.arm_actual_xyz = [245.0, -15.0, 42.0]
            r_ok = self._run_cli("move", "245", "-15", "60", url=url)
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
            d_ok = json.loads(r_ok.stdout)
            self.assertEqual(
                set(d_ok.keys()),
                {
                    "ok",
                    "arrived",
                    "stalled",
                    "arm_xyz",
                    "total_calls",
                    "max_calls",
                    "remaining_calls",
                    "wall_time_s",
                    "max_wall_s",
                    "remaining_wall_s",
                },
            )
            self.assertEqual(d_ok["arm_xyz"], [245.0, -15.0, 60.0])
            self.assertEqual(d_ok["max_calls"], 24)
            self.assertEqual(d_ok["remaining_calls"], 20)
            self.assertEqual(d_ok["max_wall_s"], 480.0)
            self.assertEqual(d_ok["remaining_wall_s"], 467.5)
            self.assertNotIn("attached_block", r_ok.stdout)

            # Out-of-bounds moves MUST fail locally with zero HTTP requests
            sim.requests.clear()
            for bad_args in (
                ("149", "0", "80"),
                ("301", "0", "80"),
                ("250", "-41", "80"),
                ("250", "41", "80"),
                ("250", "0", "-1"),
                ("250", "0", "141"),
            ):
                r_bad = self._run_cli("move", *bad_args, url=url)
                self.assertNotEqual(r_bad.returncode, 0, bad_args)
                self.assertFalse(json.loads(r_bad.stdout)["ok"])
            self.assertEqual(sim.requests, [])
        finally:
            sim.stop()

    def test_drive_commands_stop_safety_no_odom_and_bounds(self):
        sim = _MockSimServer(support_agent_obs=True)
        url = sim.start()
        try:
            # Valid lin, ang (negative), and arc — must NOT hit /api/agent/observation or /api/state
            r_lin = self._run_cli("drive", "lin", "0.2", "0.08", url=url)
            self.assertEqual(r_lin.returncode, 0, r_lin.stderr)
            d_lin = json.loads(r_lin.stdout)
            self.assertEqual(
                d_lin,
                {
                    "ok": True,
                    "mode": "lin",
                    "vx": 0.2,
                    "wz": 0.0,
                    "dur": 0.08,
                    "total_calls": 4,
                    "max_calls": 24,
                    "remaining_calls": 20,
                    "wall_time_s": 12.5,
                    "max_wall_s": 480.0,
                    "remaining_wall_s": 467.5,
                },
            )
            self.assertNotIn("odom", r_lin.stdout)

            obs_reqs = [p for (_m, p, _b) in sim.requests if p in ("/api/agent/observation", "/api/state")]
            self.assertEqual(obs_reqs, [], f"drive must not fetch observation/state, got {obs_reqs}")

            cmd_vels = [b for (m, p, b) in sim.requests if m == "POST" and p == "/api/cmd_vel"]
            self.assertEqual(len(cmd_vels), 2)
            self.assertAlmostEqual(cmd_vels[0]["vx"], 0.2)
            self.assertAlmostEqual(cmd_vels[1]["vx"], 0.0)
            self.assertAlmostEqual(cmd_vels[1]["wz"], 0.0)

            r_ang = self._run_cli("drive", "ang", "-0.8", "0.06", url=url)
            self.assertEqual(r_ang.returncode, 0, r_ang.stderr)
            d_ang = json.loads(r_ang.stdout)
            self.assertEqual(
                d_ang,
                {
                    "ok": True,
                    "mode": "ang",
                    "vx": 0.0,
                    "wz": -0.8,
                    "dur": 0.06,
                    "total_calls": 4,
                    "max_calls": 24,
                    "remaining_calls": 20,
                    "wall_time_s": 12.5,
                    "max_wall_s": 480.0,
                    "remaining_wall_s": 467.5,
                },
            )

            r_arc = self._run_cli("drive", "arc", "0.12", "-0.5", "0.06", url=url)
            self.assertEqual(r_arc.returncode, 0, r_arc.stderr)
            d_arc = json.loads(r_arc.stdout)
            self.assertEqual(
                d_arc,
                {
                    "ok": True,
                    "mode": "arc",
                    "vx": 0.12,
                    "wz": -0.5,
                    "dur": 0.06,
                    "total_calls": 4,
                    "max_calls": 24,
                    "remaining_calls": 20,
                    "wall_time_s": 12.5,
                    "max_wall_s": 480.0,
                    "remaining_wall_s": 467.5,
                },
            )

            obs_reqs_all = [p for (_m, p, _b) in sim.requests if p in ("/api/agent/observation", "/api/state")]
            self.assertEqual(obs_reqs_all, [])

            # Out-of-bounds drive commands MUST fail locally with zero HTTP requests
            sim.requests.clear()
            for bad_args in (
                ("lin", "0.26", "0.2"),
                ("lin", "-0.30", "0.2"),
                ("ang", "1.25", "0.2"),
                ("ang", "-1.3", "0.2"),
                ("lin", "0.1", "0.02"),
                ("lin", "0.1", "1.6"),
                ("arc", "0.3", "0.2", "0.2"),
            ):
                r_bad = self._run_cli("drive", *bad_args, url=url)
                self.assertNotEqual(r_bad.returncode, 0, bad_args)
                self.assertFalse(json.loads(r_bad.stdout)["ok"])
            self.assertEqual(sim.requests, [])
        finally:
            sim.stop()

    def test_pump_filters_attached_block_and_stop_resets_safely(self):
        sim = _MockSimServer(support_agent_obs=True)
        url = sim.start()
        try:
            r_on = self._run_cli("pump", "on", url=url)
            self.assertEqual(r_on.returncode, 0, r_on.stderr)
            d_on = json.loads(r_on.stdout)
            self.assertEqual(
                d_on,
                {
                    "ok": True,
                    "pump_on": True,
                    "total_calls": 4,
                    "max_calls": 24,
                    "remaining_calls": 20,
                    "wall_time_s": 12.5,
                    "max_wall_s": 480.0,
                    "remaining_wall_s": 467.5,
                },
            )
            self.assertNotIn("attached_block", r_on.stdout)
            self.assertNotIn("vacuum_sealed", r_on.stdout)

            r_off = self._run_cli("pump", "off", url=url)
            self.assertEqual(r_off.returncode, 0, r_off.stderr)
            self.assertEqual(
                json.loads(r_off.stdout),
                {
                    "ok": True,
                    "pump_on": False,
                    "total_calls": 4,
                    "max_calls": 24,
                    "remaining_calls": 20,
                    "wall_time_s": 12.5,
                    "max_wall_s": 480.0,
                    "remaining_wall_s": 467.5,
                },
            )

            sim.requests.clear()
            r_stop = self._run_cli("stop", url=url)
            self.assertEqual(r_stop.returncode, 0, r_stop.stderr)
            self.assertEqual(json.loads(r_stop.stdout), {"ok": True})
            post_seq = [(p, b) for (m, p, b) in sim.requests if m == "POST"]
            self.assertEqual([p for p, _ in post_seq], ["/api/cmd_vel", "/api/pump", "/api/arm_position"])
            self.assertEqual((post_seq[0][1]["vx"], post_seq[0][1]["wz"]), (0.0, 0.0))
            self.assertFalse(post_seq[1][1]["on"])
            self.assertEqual(
                (post_seq[2][1]["x"], post_seq[2][1]["y"], post_seq[2][1]["z"], post_seq[2][1]["wait"]),
                (250.0, 0.0, 110.0, True),
            )
        finally:
            sim.stop()

    def test_http_409_episode_termination_across_commands(self):
        sim = _MockSimServer(support_agent_obs=True)
        sim.terminated = True
        sim.failed_reason = "CONTAINER_DISTURBED"
        url = sim.start()
        try:
            with tempfile.TemporaryDirectory(prefix="carctl-409-") as td:
                for cmd_args in (
                    ("observe",),
                    ("move", "250", "0", "80"),
                    ("drive", "lin", "0.1", "0.1"),
                    ("pump", "on"),
                    ("stop",),
                ):
                    res = self._run_cli(*cmd_args, cwd=td, url=url)
                    self.assertEqual(res.returncode, 3, f"{cmd_args}: stdout={res.stdout} stderr={res.stderr}")
                    data = json.loads(res.stdout)
                    self.assertFalse(data["ok"])
                    self.assertTrue(data["terminated"])
                    self.assertTrue(data["stop_now"])
                    self.assertEqual(data["failed_reason"], "CONTAINER_DISTURBED")
                    self.assertEqual(data["strict_score"], 0)
                    self.assertIn("terminated", data["error"].lower())
                    self.assertIn("stop immediately", data["error"].lower())
        finally:
            sim.stop()


if __name__ == "__main__":
    unittest.main()
