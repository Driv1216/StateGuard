import { expect, it } from "vitest";

import type { RunSummary } from "../../api/contracts";
import { runHeadline } from "./OverviewPage";

const summary = (values: Partial<RunSummary>): RunSummary => ({
  verified_pass: 0, verified_fail: 0, static_warning: 0, needs_input: 0, unverified: 0, not_applicable: 0,
  dynamic_coverage_numerator: 0, dynamic_coverage_denominator: 0,
  evidence_tiers: { no_tier: 0, e0_discovered: 0, e1_resolved: 0, e2_static_verified: 0, e3_dynamic_verified: 0, e4_razorpay_grounded: 0 },
  ...values,
});

it("never lets an unproven check sound like a pass", () => {
  expect(runHeadline(summary({ verified_pass: 12, verified_fail: 1 }))).toBe("1 payment check failed.");
  expect(runHeadline(summary({ verified_pass: 12, unverified: 1 }))).toBe("No proven failure, but 1 check is still open.");
  expect(runHeadline(summary({ verified_pass: 12, needs_input: 1, static_warning: 1 }))).toBe("No proven failure, but 2 checks are still open.");
  expect(runHeadline(summary({ verified_pass: 13, not_applicable: 2 }))).toBe("All 13 checks that apply passed.");
  expect(runHeadline(summary({ not_applicable: 2 }))).toBe("This run proved nothing yet.");
});
