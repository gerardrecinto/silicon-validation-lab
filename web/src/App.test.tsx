import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from './App';
import type { Run, Source } from './api';

const run = (id: number, state: string, voltage: number): Run => ({
  id, version: 'fw-2', kind: 'sim', corner: 'SS', voltage, temp_c: 105, state, attempts: 1, device_id: 'd1',
  batch: 'fw-2', timing_margin: state === 'passed' ? 0.2 : -0.01,
  diagnosis: state === 'failed'
    ? { category: 'electrical_thermal', confidence: 1, suggested_action: 'Compare at nominal.', evidence: [{ line: 2, text: 'timing margin below limit' }] }
    : null,
});

const source: Source = {
  demo: true,
  overview: async () => ({ runs: [run(2, 'failed', 0.7), run(1, 'passed', 0.8)], devices: [], inventory: [], gates: [] }),
  detail: async (id) => ({ id, digest: 'abc', result: { log: 'line', synthetic: true } }),
};

test('failed point shows its cited evidence', async () => {
  render(<App source={source} />);
  await userEvent.click(await screen.findByRole('button', { name: /SS 0.7 volts 105 degrees failed/ }));
  expect(await screen.findByText(/Suggested cause: electrical_thermal/)).toBeInTheDocument();
  expect(screen.getByText(/log line 2/)).toBeInTheDocument();
});

test('state filter narrows the table', async () => {
  render(<App source={source} />);
  await userEvent.selectOptions(await screen.findByLabelText('State'), 'passed');
  expect(screen.queryByRole('button', { name: '#2' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '#1' })).toBeInTheDocument();
});

test('API failure says what to do', async () => {
  render(<App source={{ ...source, overview: async () => { throw new Error('API down. Run: make demo'); } }} />);
  expect(await screen.findByRole('alert')).toHaveTextContent('make demo');
});
