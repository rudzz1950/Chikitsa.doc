import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return process.env.NODE_ENV === "development"
      ? [{ source: "/api/v1/:path*", destination: "http://127.0.0.1:8000/v1/:path*" }]
      : [];
  },
};

export default nextConfig;
