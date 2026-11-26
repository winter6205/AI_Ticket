/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  experimental: {
    // Exceeds 20s AI analysis + 6s Feishu delivery + DB/serialization overhead.
    proxyTimeout: 65000,
  },
  async rewrites() {
    const target = process.env.BACKEND_INTERNAL_URL || "http://backend:8000";
    return [
      {
        source: "/api/:path*",
        destination: `${target}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
