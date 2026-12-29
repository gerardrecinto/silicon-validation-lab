"""Flask REST API. Reads are open on localhost, writes need the bearer token."""
import csv
import io
import json
import logging
import os
import uuid

from flask import Flask, Response, abort, g, jsonify, request, send_from_directory

from . import pvt, store

log = logging.getLogger("lab")


def create_app(database_url=None, token=None, static=None):
    token = token or os.environ.get("LAB_TOKEN")
    if not token or len(token) < 16:
        raise RuntimeError("set LAB_TOKEN to at least 16 characters (make env does it)")
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 2_000_000
    with store.connect(database_url) as db:
        store.init(db)

    def db():
        if "db" not in g:
            g.db = store.connect(database_url)
        return g.db

    @app.teardown_appcontext
    def close(_):
        if "db" in g:
            g.db.close()

    @app.before_request
    def guard():
        g.cid = request.headers.get("X-Correlation-ID", "")[:64] or uuid.uuid4().hex
        if request.method == "POST" and request.headers.get("Authorization") != f"Bearer {token}":
            abort(401)

    @app.after_request
    def access_log(resp):
        resp.headers["X-Correlation-ID"] = g.get("cid", "")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        log.info(json.dumps({"event": "http", "method": request.method, "path": request.path,
                             "status": resp.status_code, "correlation_id": g.get("cid")}))
        return resp

    def body(*required):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or any(k not in data for k in required):
            abort(400, f"JSON object with {', '.join(required)} required")
        return data

    @app.errorhandler(store.Stale)
    def stale(e):
        return jsonify(error=str(e)), 409

    @app.errorhandler(PermissionError)
    def forbidden(e):
        return jsonify(error=str(e)), 403

    @app.errorhandler(ValueError)
    def bad(e):
        return jsonify(error=str(e)), 400

    @app.errorhandler(KeyError)
    def missing(e):
        return jsonify(error=f"not found: {e.args[0]}"), 404

    for code in (400, 401, 404, 413):
        app.register_error_handler(code, lambda e: (jsonify(error=e.description), e.code))

    @app.get("/healthz")
    def health():
        db().execute("SELECT 1")
        return {"ok": True}

    @app.get("/api/builds")
    def builds():
        return jsonify(db().execute("SELECT * FROM builds ORDER BY id").fetchall())

    @app.post("/api/builds")
    def add_build():
        d = body("version", "git_sha")
        return jsonify(store.add_build(db(), str(d["version"]), str(d["git_sha"]), float(d.get("slowdown", 0)))), 201

    @app.post("/api/devices")
    def add_device():
        d = body("id", "kind", "corner")
        if d["kind"] not in ("sim", "qemu") or d["corner"] not in pvt.CORNERS:
            raise ValueError("kind must be sim or qemu, corner must be TT, FF or SS")
        store.add_device(db(), str(d["id"]), d["kind"], d["corner"])
        return {"id": d["id"]}, 201

    @app.get("/api/devices")
    def devices():
        return jsonify(db().execute("SELECT * FROM devices ORDER BY id").fetchall())

    @app.post("/api/devices/<device_id>/claim")
    def claim(device_id):
        run = store.claim(db(), device_id)
        return jsonify(run) if run else ("", 204)

    @app.post("/api/devices/<device_id>/release")
    def release(device_id):
        d = body("approver", "reason")
        store.unquarantine(db(), device_id, str(d["approver"]), str(d["reason"]))
        return {"ok": True}

    @app.post("/api/schedule")
    def schedule():
        d = body("build_id", "batch")
        kind = d.get("kind", "sim")
        if kind not in ("sim", "qemu"):
            raise ValueError("kind must be sim or qemu")
        if not db().execute("SELECT 1 FROM builds WHERE id=%s", (int(d["build_id"]),)).fetchone():
            raise KeyError(f"build {d['build_id']}")
        n = store.schedule(db(), int(d["build_id"]), str(d["batch"]), kind, int(d.get("priority", 0)))
        return {"queued": n}, 201 if n else 200

    @app.get("/api/runs")
    def runs():
        limit = max(1, min(request.args.get("limit", 100, type=int), 500))
        offset = max(0, request.args.get("offset", 0, type=int))
        rows = db().execute(
            "SELECT r.id, b.version, r.kind, r.corner, r.voltage, r.temp_c, r.state, r.attempts, r.device_id, "
            "r.batch, r.diagnosis, r.digest, r.created, r.started, r.finished, "
            "(r.result->>'timing_margin')::real AS timing_margin "
            "FROM runs r JOIN builds b ON b.id=r.build_id "
            "WHERE (%(state)s::text IS NULL OR r.state=%(state)s) AND (%(batch)s::text IS NULL OR r.batch=%(batch)s) "
            "ORDER BY r.id DESC LIMIT %(limit)s OFFSET %(offset)s",
            {"state": request.args.get("state"), "batch": request.args.get("batch"),
             "limit": limit, "offset": offset}).fetchall()
        return jsonify(rows)

    @app.get("/api/runs/<int:run_id>")
    def one_run(run_id):
        row = db().execute("SELECT * FROM runs WHERE id=%s", (run_id,)).fetchone()
        if not row:
            raise KeyError(f"run {run_id}")
        row.pop("lease_token")
        if row["result"] and "latency_us" in row["result"]:
            row["stats"] = {m: pvt.summary(row["result"][m]) for m in ("fmax_mhz", "latency_us", "power_w")}
        return jsonify(row)

    @app.post("/api/runs/<int:run_id>/heartbeat")
    def heartbeat(run_id):
        if not store.heartbeat(db(), run_id, str(body("lease_token")["lease_token"])):
            raise store.Stale("lease is no longer yours")
        return {"ok": True}

    @app.post("/api/runs/<int:run_id>/result")
    def result(run_id):
        state = store.complete(db(), run_id, request.headers.get("X-Lease-Token", ""), request.get_data(),
                               request.headers.get("X-Signature", ""), token)
        return {"state": state}

    @app.post("/api/runs/<int:run_id>/cancel")
    def cancel(run_id):
        store.cancel(db(), run_id)
        return {"ok": True}

    @app.post("/api/batches/<batch>/gate")
    def gate(batch):
        return jsonify(store.gate(db(), batch))

    @app.get("/api/gates")
    def gates():
        return jsonify([r["report"] for r in db().execute("SELECT report FROM gates ORDER BY created DESC LIMIT 50")])

    @app.get("/api/inventory")
    def inventory():
        return jsonify(db().execute("SELECT *, qty < min_qty AS reorder FROM inventory ORDER BY part").fetchall())

    @app.post("/api/inventory")
    def set_inventory():
        d = body("part", "qty")
        qty, min_qty = int(d["qty"]), int(d.get("min_qty", 1))
        if qty < 0:
            raise ValueError("qty cannot be negative")
        db().execute("INSERT INTO inventory VALUES (%s,%s,%s) ON CONFLICT (part) DO UPDATE "
                     "SET qty=EXCLUDED.qty, min_qty=EXCLUDED.min_qty", (str(d["part"]), qty, min_qty))
        return {"ok": True}, 201

    @app.get("/api/requests")
    def requests_():
        return jsonify(db().execute("SELECT * FROM service_requests ORDER BY id DESC LIMIT 200").fetchall())

    @app.post("/api/requests")
    def add_request():
        d = body("summary")
        row = db().execute("INSERT INTO service_requests(device_id, summary) VALUES (%s,%s) RETURNING *",
                           (d.get("device_id"), str(d["summary"])[:500])).fetchone()
        return jsonify(row), 201

    @app.get("/api/export.csv")
    def export():
        """One row per finished run. Loads straight into Power BI, Excel or a Splunk lookup."""
        rows = db().execute(
            "SELECT r.id, r.batch, b.version, b.git_sha, r.kind, r.corner, r.voltage, r.temp_c, r.state, "
            "r.device_id, r.diagnosis->>'category' AS category, r.started, r.finished, r.result "
            "FROM runs r JOIN builds b ON b.id=r.build_id WHERE r.finished IS NOT NULL ORDER BY r.id").fetchall()
        cols = ["id", "batch", "version", "git_sha", "kind", "corner", "voltage", "temp_c", "state", "device_id",
                "category", "started", "finished", "fmax_mhz_mean", "latency_us_p95", "power_w_mean",
                "timing_margin", "synthetic"]
        out = io.StringIO()
        w = csv.DictWriter(out, cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            res = r.pop("result") or {}
            if "latency_us" in res:
                r["fmax_mhz_mean"] = round(pvt.summary(res["fmax_mhz"])["mean"], 2)
                r["latency_us_p95"] = round(pvt.percentile(res["latency_us"], 95), 4)
                r["power_w_mean"] = round(pvt.summary(res["power_w"])["mean"], 4)
                r["timing_margin"] = res["timing_margin"]
            r["synthetic"] = res.get("synthetic", False)
            w.writerow(r)
        return Response(out.getvalue(), mimetype="text/csv")

    @app.get("/metrics")
    def metrics():
        lines = []
        for name, sql, label in (
                ("lab_runs", "SELECT state AS k, count(*) AS n FROM runs GROUP BY 1", "state"),
                ("lab_devices", "SELECT state AS k, count(*) AS n FROM devices GROUP BY 1", "state")):
            lines.append(f"# TYPE {name} gauge")
            lines += [f'{name}{{{label}="{r["k"]}"}} {r["n"]}' for r in db().execute(sql)]
        wait = db().execute("SELECT coalesce(extract(epoch FROM now()-min(created)),0) AS s "
                            "FROM runs WHERE state='queued'").fetchone()["s"]
        lines += ["# TYPE lab_oldest_queued_seconds gauge", f"lab_oldest_queued_seconds {float(wait):.0f}"]
        return Response("\n".join(lines) + "\n", mimetype="text/plain")

    if static:
        @app.get("/", defaults={"path": "index.html"})
        @app.get("/<path:path>")
        def web(path):
            return send_from_directory(static, path)
    return app


def main():
    from waitress import serve
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    static = os.environ.get("LAB_STATIC")
    serve(create_app(static=static), host=os.environ.get("LAB_HOST", "127.0.0.1"),
          port=int(os.environ.get("LAB_PORT", "8000")), threads=16)


if __name__ == "__main__":
    main()
