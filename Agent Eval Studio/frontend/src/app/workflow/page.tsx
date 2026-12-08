"use client";
/* 2026-12-08 IA restructure: the Workflow page was split by job (see components/WorkflowParts.tsx). Old links land on
   Benchmarks; the other parts live on Datasets (imports), Settings (live agent, text judge) and Data labeling (spot). */
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { Loading } from "@/components/ui";

export default function WorkflowRedirect() {
  const router = useRouter();
  useEffect(() => { router.replace("/benchmarks/"); }, [router]);
  return <Loading />;
}
