import { useCallback, useEffect, useState } from 'react';
import type { Detail, Overview, Run, Source } from './api';

const PAGE = 12;
const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

function Heatmap({ runs, onPick }: { runs: Run[]; onPick: (id: number) => void }) {
  const sim = runs.filter((r) => r.kind === 'sim');
  const corners = ['SS', 'TT', 'FF'];
  const volts = [...new Set(sim.map((r) => r.voltage))].sort((a, b) => b - a);
  const temps = [...new Set(sim.map((r) => r.temp_c))].sort((a, b) => a - b);
  return (
    <div className="heat">
      {corners.map((corner) => (
        <table key={corner}>
          <caption>{corner} corner: timing margin</caption>
          <thead><tr><th scope="col">V / °C</th>{temps.map((t) => <th scope="col" key={t}>{t}</th>)}</tr></thead>
          <tbody>
            {volts.map((v) => (
              <tr key={v}>
                <th scope="row">{v.toFixed(2)}</th>
                {temps.map((t) => {
                  const run = sim.find((r) => r.corner === corner && r.voltage === v && r.temp_c === t);
                  if (!run) return <td key={t}>-</td>;
                  const m = run.timing_margin ?? 0;
                  const tone = run.state !== 'passed' ? 'bad' : m < 0.1 ? 'warn' : 'good';
                  return (
                    <td key={t}>
                      <button className={tone} onClick={() => onPick(run.id)}
                        aria-label={`${corner} ${v} volts ${t} degrees ${run.state} margin ${pct(m)}`}>
                        {run.state === 'passed' ? pct(m) : run.state.toUpperCase()}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </div>
  );
}

function RunDetail({ run, detail }: { run: Run; detail: Detail }) {
  return (
    <section aria-label="Run detail">
      <h2>Run {run.id}: {run.version}, {run.corner} {run.voltage} V {run.temp_c} °C</h2>
      <p>{run.state} on {run.device_id ?? 'no device'}, attempt {run.attempts}.{' '}
        {detail.result?.synthetic === false ? 'Real firmware boot on QEMU.' : 'Synthetic measurements.'}</p>
      {detail.stats && (
        <table>
          <thead><tr><th>metric</th><th>n</th><th>mean</th><th>stdev</th><th>p95</th><th>95% CI</th></tr></thead>
          <tbody>
            {Object.entries(detail.stats).map(([name, s]) => (
              <tr key={name}><th scope="row">{name}</th><td>{s.n}</td><td>{s.mean.toFixed(3)}</td>
                <td>{s.stdev.toFixed(3)}</td><td>{s.p95.toFixed(3)}</td>
                <td>{s.ci95.map((v) => v.toFixed(3)).join(' to ')}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      {run.diagnosis && (
        <div className="diag">
          <h3>Suggested cause: {run.diagnosis.category} (confidence {pct(run.diagnosis.confidence)}, not verified)</h3>
          <ul>{run.diagnosis.evidence.map((e) => <li key={e.line}>log line {e.line}: <code>{e.text}</code></li>)}</ul>
          <p>Next step, after a person approves: {run.diagnosis.suggested_action}</p>
        </div>
      )}
      {detail.result && <pre tabIndex={0} aria-label="Run log">{detail.result.log}</pre>}
      <p className="digest">result sha256 {detail.digest}</p>
    </section>
  );
}

export default function App({ source }: { source: Source }) {
  const [data, setData] = useState<Overview>();
  const [error, setError] = useState('');
  const [batch, setBatch] = useState('');
  const [state, setState] = useState('');
  const [page, setPage] = useState(0);
  const [picked, setPicked] = useState<{ run: Run; detail: Detail }>();

  const load = useCallback(() => {
    source.overview().then((d) => { setData(d); setError(''); }).catch((e: Error) => setError(e.message));
  }, [source]);

  useEffect(() => {
    load();
    if (source.demo) return;
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, [load, source]);

  if (!data) return <main><p role={error ? 'alert' : 'status'}>{error || 'Loading runs...'}</p></main>;

  const batches = [...new Set(data.runs.map((r) => r.batch))];
  const current = batch || batches[0] || '';
  const inBatch = data.runs.filter((r) => r.batch === current);
  const rows = inBatch.filter((r) => !state || r.state === state);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const at = Math.min(page, pages - 1);
  const gate = data.gates.find((g) => g.batch === current);
  const pick = (id: number) => {
    const run = data.runs.find((r) => r.id === id)!;
    source.detail(id).then((detail) => setPicked({ run, detail })).catch((e: Error) => setError(e.message));
  };
  const count = (s: string) => inBatch.filter((r) => r.state === s).length;

  return (
    <main>
      <header>
        <h1>Silicon Validation Lab</h1>
        <p className="banner">
          Simulated devices and synthetic measurements. QEMU runs boot real firmware. No physical silicon.
          {source.demo && ' This page replays data recorded from a local run.'}
        </p>
      </header>
      {error && <p role="alert">{error}</p>}
      {batches.length === 0 && <p>No runs yet. Run <code>make demo</code>.</p>}
      <label>Firmware batch{' '}
        <select value={current} onChange={(e) => { setBatch(e.target.value); setPage(0); setPicked(undefined); }}>
          {batches.map((b) => <option key={b}>{b}</option>)}
        </select>
      </label>
      <dl className="tiles">
        {['passed', 'failed', 'running', 'queued'].map((s) => <div key={s}><dt>{s}</dt><dd>{count(s)}</dd></div>)}
      </dl>
      {gate && (
        <section aria-label="Quality gate">
          <h2>Quality gate: <span className={gate.verdict === 'promoted' ? 'good tag' : 'bad tag'}>{gate.verdict}</span></h2>
          {gate.baseline && <p>Compared with last known-good {gate.baseline}. {gate.problems.length} problems.</p>}
          <ul>{gate.problems.slice(0, 5).map((p, i) => <li key={i}>run {p.run} at {p.point.join(' / ')}: {p.why}</li>)}</ul>
        </section>
      )}
      <Heatmap runs={inBatch} onPick={pick} />
      {picked && <RunDetail {...picked} />}
      <section aria-label="Runs">
        <h2>Runs</h2>
        <label>State{' '}
          <select value={state} onChange={(e) => { setState(e.target.value); setPage(0); }}>
            <option value="">all</option>
            {['queued', 'running', 'passed', 'failed', 'error', 'cancelled'].map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <div className="scroll" tabIndex={0} role="region" aria-label="Run table">
          <table>
            <thead><tr><th>run</th><th>kind</th><th>point</th><th>device</th><th>state</th></tr></thead>
            <tbody>
              {rows.slice(at * PAGE, at * PAGE + PAGE).map((r) => (
                <tr key={r.id}>
                  <td><button className="link" onClick={() => pick(r.id)}>#{r.id}</button></td>
                  <td>{r.kind}</td><td>{r.corner} {r.voltage} V {r.temp_c} °C</td><td>{r.device_id}</td><td>{r.state}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <button disabled={at === 0} onClick={() => setPage(at - 1)}>Previous</button>{' '}
        page {at + 1} of {pages}{' '}
        <button disabled={at >= pages - 1} onClick={() => setPage(at + 1)}>Next</button>
      </section>
      <section aria-label="Lab">
        <h2>Devices and parts</h2>
        <ul>{data.devices.map((d) => <li key={d.id}>{d.id}: {d.kind} {d.corner}, {d.state}</li>)}</ul>
        <ul>{data.inventory.map((p) => <li key={p.part}>{p.part}: {p.qty} on hand{p.reorder && <strong> reorder (minimum {p.min_qty})</strong>}</li>)}</ul>
      </section>
    </main>
  );
}
