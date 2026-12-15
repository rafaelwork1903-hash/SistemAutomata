import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  output: "standalone",
  ...(process.env.CONTROL_PLANE_API_DIR
    ? {
        env: {
          NEXT_PUBLIC_API_URL: "",
        },
      }
    : {}),
};

export default nextConfig;
