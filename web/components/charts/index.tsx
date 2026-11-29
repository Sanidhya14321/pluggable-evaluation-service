"use client";

import dynamic from "next/dynamic";

import { Skeleton } from "../ui/primitives";

const loading = () => <Skeleton className="h-60 w-full" />;

export const SamplesChart = dynamic(() => import("./recharts").then((m) => m.SamplesChart), { ssr: false, loading });
export const ReliabilityChart = dynamic(() => import("./recharts").then((m) => m.ReliabilityChart), { ssr: false, loading });
export const GroupBars = dynamic(() => import("./recharts").then((m) => m.GroupBars), { ssr: false, loading });
export const PsiBars = dynamic(() => import("./recharts").then((m) => m.PsiBars), { ssr: false, loading });
