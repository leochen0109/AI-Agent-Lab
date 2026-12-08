"use client";
/* 2026-12-08 IA restructure: result review lives in Data labeling ("Result review" tab); old links keep their ?id=. */
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { Loading } from "@/components/ui";

export default function ReviewsRedirect() {
  const router = useRouter();
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    q.set("tab", "review");
    router.replace(`/labeling/?${q.toString()}`);
  }, [router]);
  return <Loading />;
}
