import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // standalone — минимальный рантайм для контейнера
  output: "standalone",
  agentRules: false,
};

export default nextConfig;
