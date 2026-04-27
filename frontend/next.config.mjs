/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "export",
  trailingSlash: true,
  // `next dev` only: proxy API to FastAPI so accidental relative `/api/...` calls still work.
  async rewrites() {
    if (process.env.NODE_ENV !== "development") {
      return [];
    }
    return [
      {
        source: "/api/:path*",
        destination: "http://127.0.0.1:8000/api/:path*",
      },
    ];
  },
  images: {
    unoptimized: true,
  },
  webpack: (config, { dev }) => {
    // Dev-only: stale webpack filesystem cache can reference missing numeric chunks (e.g. ./948.js)
    // after refactors or interrupted compiles—especially when loading the internal _not-found route.
    if (dev) {
      config.cache = false;
    }
    return config;
  },
};

export default nextConfig;
