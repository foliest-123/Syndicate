/* Banking cards use the same block definitions and icons as the Studio library. */
import type { BlockType } from "./studio-mock";
import { DatabaseIcon, FileTextIcon, GitCompareIcon, GitMergeIcon, ListChecksIcon, SendIcon, ShieldCheckIcon, SigmaIcon, SparklesIcon, UserCheckIcon } from "@/lib/icons";

export const syndicateBlockTypes: Record<string, BlockType> = {
  validate_data: { type: "validate_data", title: "Validate banking data", description: "Check required data and policy", kind: "check", icon: ShieldCheckIcon, fields: [] },
  categorise_transactions: { type: "categorise_transactions", title: "Categorise transactions", description: "Rules, model or hybrid", kind: "automated", icon: GitCompareIcon, fields: [{ key: "mode", label: "Mode", type: "select", options: ["rules_only", "hybrid", "model_only"] }, { key: "confidence_threshold", label: "Confidence threshold", type: "number", min: 0, max: 1, step: 0.05 }, { key: "batch_size", label: "Model batch size", type: "number", min: 1, max: 200, step: 1 }, { key: "max_output_tokens", label: "Maximum output tokens", type: "number", min: 1024, max: 65536, step: 1024 }] },
  compute_kpis: { type: "compute_kpis", title: "Calculate customer KPIs", description: "Income, obligations and savings", kind: "automated", icon: SigmaIcon, fields: [] },
  detect_intent: { type: "detect_intent", title: "Detect home-loan intent", description: "Apply the four intent signals", kind: "check", icon: ListChecksIcon, fields: [] },
  build_graph: { type: "build_graph", title: "Build customer graph", description: "Accounts, employers and loans", kind: "automated", icon: GitMergeIcon, fields: [] },
  pre_underwrite: { type: "pre_underwrite", title: "Pre-underwrite customers", description: "Policy decisions with evidence", kind: "ai", icon: SparklesIcon, fields: [] },
  policy_guard: { type: "policy_guard", title: "Check credit policy", description: "Independently validate outcomes", kind: "check", icon: ShieldCheckIcon, fields: [] },
  approval_gate: { type: "approval_gate", title: "Prepare officer review", description: "Offer batch and referral packs", kind: "automated", icon: FileTextIcon, fields: [] },
  banking_approval: { type: "banking_approval", title: "Credit officer approval", description: "Pending in a test run", kind: "approval", icon: UserCheckIcon, fields: [] },
  send_offer: { type: "send_offer", title: "Prepare approved offers", description: "Local outbox after approval", kind: "automated", icon: SendIcon, fields: [] },
};

export const bankingStages = ["Sense", "Decide", "Approve", "Act"] as const;
export const bankingTables = ["customers", "accounts", "transactions", "employers", "bureau_summary", "bureau_loans", "label_queue"];
export const bankingDataIcon = DatabaseIcon;

/** Field names match compute_kpis/models.py and the final decision schema. */
export const bankingKpiDetails: Record<string, { field: string; description: string }> = {
  "Net monthly income": { field: "net_monthly_income", description: "Monthly income calculated from categorised transactions, in INR." },
  "Salary months (12 months)": { field: "salary_months_12", description: "Number of months with salary credits in the 12-month history." },
  "Income swing flag": { field: "income_swing_flag", description: "Whether income variation exceeds the configured policy threshold." },
  "Existing obligations": { field: "existing_obligations", description: "Existing monthly loan obligations, in INR." },
  "Savings rise months": { field: "savings_rise_months", description: "Number of month-to-month increases in the savings balance history." },
  "Savings change (12 months)": { field: "savings_delta_12m", description: "Change in savings balance over 12 months, in INR." },
  "Qualifying rent months (12 months)": { field: "rent_months_ok_12", description: "Months whose rent payments satisfy the configured rent-to-income criterion." },
  "Property payments (6 months)": { field: "property_count_6m", description: "Count of categorised property-related payments in the six-month window." },
  "Loan ending flag": { field: "loan_ending_flag", description: "Whether an existing loan is ending within the configured intent window." },
  "Existing bank mortgage": { field: "has_bank_mortgage", description: "Whether the customer already holds a mortgage with this bank, including relevant joint accounts." },
  "Score band": { field: "score_band", description: "Bureau credit score band used by the credit policy." },
  "Defaults (24 months)": { field: "defaults_24m", description: "Bureau-reported defaults during the last 24 months." },
  "Maximum offer amount": { field: "max_amount", description: "Maximum home-loan amount in the final decision, in INR; available for offer decisions." },
  "Offer rate band": { field: "rate_band", description: "Policy rate band in the final offer decision. This is a band identifier, not an interest percentage." },
};

/** A one-line reason an officer can act on, from the decision's policy clauses (data/out/policy/credit_policy.md). */
export function decisionReason(row: { decision: string; has_intent: boolean; deciding_clauses: string[] }): string {
  const c = new Set(row.deciding_clauses);
  if (row.decision === "offer") return "Passes salary history, affordability and credit score checks";
  if (row.decision === "refer") {
    const reasons = [
      c.has("§3.3") && "Self-employed income swings more than 30% month to month",
      c.has("§3.4") && "Large credit with no stated source",
      c.has("§3.5") && "Credit described as a gift",
    ].filter(Boolean);
    return reasons.length ? reasons.join(" · ") : "Needs an officer's review";
  }
  if (c.has("§4.1")) return "Recent default, or credit score band D or E";
  if (c.has("§3.2") || c.has("§4.2")) return "Salary not received in each of the last 12 months";
  if (c.has("§3.1") || c.has("§4.3")) return "Existing loan payments leave no room for a new EMI";
  if (!row.has_intent) return "No home-loan intent signals";
  if (c.has("§1.2")) return "Already holds a mortgage with the bank";
  return "Not eligible under the credit policy";
}
