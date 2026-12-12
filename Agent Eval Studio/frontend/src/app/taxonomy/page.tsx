"use client";
// V6.1: 视频 Taxonomy (tax-video-v1, 3DCodeFactory structure). The tax-v1/v2 explorer moved to components/legacy/TaxonomyLegacy.tsx.
import React from "react";
import { PageHead } from "@/components/ui";
import { VideoTaxonomy } from "@/components/VideoTaxonomy";

export default function Taxonomy() {
  return (
    <div className="fade-in">
      <PageHead title="视频 Taxonomy" sub="结构采用 3DCodeFactory 的 10 个一级域、56 个叶子；每个任务按画面主体打一个主叶子和若干其他叶子" />
      <VideoTaxonomy />
    </div>
  );
}
