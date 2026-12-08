"use client";
/* Settings (2026-12-08 IA restructure): which model plays each role, and whether the live video agent and the text
   judge are reachable. Moved here from the Workflow page and the scattered selectors. */
import { Card, PageHead } from "@/components/ui";
import { ModelSelector } from "@/components/ModelSelector";
import { WorkflowWorkspace } from "@/components/WorkflowParts";
import { useT } from "@/lib/i18n";

const ROLES: [string, string][] = [
  ["llm_model", "Turns a written brief into a structured requirement and generates tasks."],
  ["text_judge_model", "Independent judge of scripts, storyboards and prompts. Must not be the model the agent runs on."],
  ["vlm_model", "Looks at rendered frames (advisory only, never part of the workflow score)."],
  ["improver_model", "Proposes fixes in the improvement loop from dev-split failures."],
];

export default function Settings() {
  const tr = useT();
  return (
    <div className="fade-in space-y-3">
      <PageHead title={tr("Settings")} sub={tr("Models used by the platform and the connection to the video agent. A change applies to new runs only.")} />
      <Card title={tr("Models")} sub={tr("Saved on the server; nothing is switched on its own.")}>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mt-2" data-testid="settings-models">
          {ROLES.map(([role, hint]) => (
            <div key={role}>
              <ModelSelector role={role} variant="field" />
              <div className="faint text-[11.5px] mt-1">{tr(hint)}</div>
            </div>
          ))}
        </div>
      </Card>
      <WorkflowWorkspace sections={["status"]} />
    </div>
  );
}
