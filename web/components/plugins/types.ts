import type { ReactNode } from "react";

import type { CaseDetail, CheckView } from "@/lib/schemas";

/**
 * What a plugin may add to the generic report. Both are optional: a plugin with no entry in
 * the registry still renders through the generic views, so a new plugin needs no frontend change.
 */
export type PluginViews = {
  /** Evidence above the failing cases on a check page. */
  CheckEvidence?: (props: { check: CheckView }) => ReactNode;
  /** A failing case's evidence on a check page (one entry of check.context). */
  CaseEvidence?: (props: { check: CheckView; ctx: CheckView["context"][number] }) => ReactNode;
  /** The target's output on a case page. */
  CaseOutput?: (props: { detail: CaseDetail }) => ReactNode;
};
