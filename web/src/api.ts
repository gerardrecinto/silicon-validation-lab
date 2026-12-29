export type Run = {
  id: number; version: string; kind: 'sim' | 'qemu'; corner: string; voltage: number; temp_c: number;
  state: string; attempts: number; device_id: string | null; batch: string;
  timing_margin: number | null; diagnosis: Diagnosis | null;
};
export type Diagnosis = {
  category: string; confidence: number; suggested_action: string;
  evidence: { line: number; text: string }[];
};
export type Stats = { n: number; mean: number; stdev: number; p95: number; ci95: number[] };
export type Detail = {
  id: number; digest: string | null; stats?: Record<string, Stats>;
  result: { log: string; synthetic?: boolean } | null;
};
export type Device = { id: string; kind: string; corner: string; state: string };
export type Part = { part: string; qty: number; min_qty: number; reorder: boolean };
export type Gate = { batch: string; verdict: string; baseline?: string | null; problems: { run: number; why: string; point: (string | number)[] }[] };
export type Overview = { runs: Run[]; devices: Device[]; inventory: Part[]; gates: Gate[] };

export interface Source {
  demo: boolean;
  overview(): Promise<Overview>;
  detail(id: number): Promise<Detail>;
}

async function get<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url} returned ${r.status}. Is the API up? Run: make demo`);
  return r.json() as Promise<T>;
}

export function liveSource(): Source {
  return {
    demo: false,
    async overview() {
      const [runs, devices, inventory, gates] = await Promise.all([
        get<Run[]>('/api/runs?limit=500'), get<Device[]>('/api/devices'), get<Part[]>('/api/inventory'),
        get<Gate[]>('/api/gates'),
      ]);
      return { runs, devices, inventory, gates };
    },
    detail: (id) => get<Detail>(`/api/runs/${id}`),
  };
}

type Snapshot = Overview & { details: Record<string, Detail> };

export function demoSource(): Source {
  let cached: Promise<Snapshot> | undefined;
  const load = () => (cached ??= get<Snapshot>('./snapshot.json'));
  return {
    demo: true,
    overview: load,
    detail: async (id) => (await load()).details[String(id)],
  };
}
