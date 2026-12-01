import { ToneChip } from "@/shared/components/chips";

/** Pass / fail / not tested as text (colour is never the only signal). */
export function TestChip({ ok }: { ok: boolean | null | undefined }) {
  if (ok === true) return <ToneChip tone="success" label="Test passed" />;
  if (ok === false) return <ToneChip tone="danger" label="Test failed" />;
  return <ToneChip tone="neutral" label="Not tested" />;
}
