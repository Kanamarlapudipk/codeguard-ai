/** @type {import('next').NextConfig} */
const nextConfig = {
  allowedDevOrigins: ["127.0.0.1", "localhost"],
  async rewrites() {
    const backendUrl =
      process.env.API_BASE_URL ||
      process.env.INTERNAL_BACKEND_URL ||
      "http://127.0.0.1:8000";
    return [
      {
        source: "/backend/:path*",
        destination: `${backendUrl.replace(/\/$/, "")}/:path*`
      }
    ];
  }
};

export default nextConfig;
