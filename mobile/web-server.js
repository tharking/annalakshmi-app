/**
 * Static server for the Expo web export + same-origin API proxy.
 * No dependencies (node:http only).
 *
 * Serves dist/ with SPA fallback and gzip, and proxies /api/* (and
 * /healthz) to BACKEND_URL so the browser only talks to this origin:
 * no CORS, and the app build uses relative EXPO_PUBLIC_API_BASE_URL=/api/v1.
 *
 * Env: PORT (Railway-injected), BACKEND_URL (e.g.
 * https://backend-staging-62aabd55.up.railway.app), DIST_DIR=dist.
 */
const http = require('http');
const https = require('https');
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const PORT = process.env.PORT || 8080;
const BACKEND_URL = (process.env.BACKEND_URL || '').replace(/\/$/, '');
const DIST = path.resolve(process.env.DIST_DIR || path.join(__dirname, 'dist'));

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
  '.gif': 'image/gif', '.svg': 'image/svg+xml', '.ico': 'image/x-icon',
  '.woff': 'font/woff', '.woff2': 'font/woff2', '.ttf': 'font/ttf',
  '.map': 'application/json', '.txt': 'text/plain; charset=utf-8',
};

function proxy(req, res) {
  if (!BACKEND_URL) {
    res.writeHead(502, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ detail: 'BACKEND_URL is not configured.' }));
    return;
  }
  const target = new URL(req.url, BACKEND_URL);
  const lib = target.protocol === 'https:' ? https : http;
  const headers = { ...req.headers, host: target.host };
  const upstream = lib.request(target, { method: req.method, headers }, (up) => {
    res.writeHead(up.statusCode, up.headers);
    up.pipe(res);
  });
  upstream.on('error', () => {
    if (!res.headersSent) {
      res.writeHead(502, { 'Content-Type': 'application/json' });
    }
    res.end(JSON.stringify({ detail: 'Backend unreachable.' }));
  });
  req.pipe(upstream);
}

function serveFile(req, res, filePath) {
  const ext = path.extname(filePath).toLowerCase();
  const type = MIME[ext] || 'application/octet-stream';
  const hashed = /-[0-9a-f]{16,}\./.test(path.basename(filePath));
  const headers = {
    'Content-Type': type,
    'Cache-Control': hashed
      ? 'public, max-age=31536000, immutable'
      : 'no-cache',
  };
  const acceptGzip = /\bgzip\b/.test(req.headers['accept-encoding'] || '');
  const compressible = /text|javascript|json|svg/.test(type);
  if (acceptGzip && compressible) {
    headers['Content-Encoding'] = 'gzip';
    res.writeHead(200, headers);
    fs.createReadStream(filePath).pipe(zlib.createGzip()).pipe(res);
  } else {
    headers['Content-Length'] = fs.statSync(filePath).size;
    res.writeHead(200, headers);
    fs.createReadStream(filePath).pipe(res);
  }
}

const server = http.createServer((req, res) => {
  const urlPath = decodeURIComponent((req.url || '/').split('?')[0]);
  const apple = urlPath === '/.well-known/apple-app-site-association';
  if (apple || urlPath === '/.well-known/assetlinks.json') {
    const { IOS_TEAM_ID, IOS_BUNDLE_IDENTIFIER, ANDROID_PACKAGE,
      ANDROID_SIGNING_SHA256 } = process.env;
    const fingerprints = (ANDROID_SIGNING_SHA256 || '').split(',').map(s => s.trim());
    const ready = apple ? IOS_TEAM_ID && IOS_BUNDLE_IDENTIFIER
      : ANDROID_PACKAGE && fingerprints.every(s => /^(?:[0-9a-f]{2}:){31}[0-9a-f]{2}$/i.test(s));
    if (!ready) {
      res.writeHead(404);
      res.end();
      return;
    }
    const association = apple
      ? { applinks: { apps: [], details: [{
          appID: IOS_TEAM_ID + '.' + IOS_BUNDLE_IDENTIFIER, paths: ['/invite/*'],
        }] } }
      : [{ relation: ['delegate_permission/common.handle_all_urls'],
          target: { namespace: 'android_app', package_name: ANDROID_PACKAGE,
            sha256_cert_fingerprints: fingerprints } }];
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(association));
    return;
  }
  if (urlPath.startsWith('/api/') || urlPath.startsWith('/healthz')
      || urlPath === '/privacy/' || urlPath.startsWith('/media/')) {
    proxy(req, res);
    return;
  }
  const candidate = path.join(DIST, urlPath === '/' ? 'index.html' : urlPath);
  if (candidate.startsWith(DIST) && fs.existsSync(candidate)
      && fs.statSync(candidate).isFile()) {
    serveFile(req, res, candidate);
    return;
  }
  // SPA fallback: client-side routes render index.html.
  serveFile(req, res, path.join(DIST, 'index.html'));
});

server.listen(PORT, () => {
  console.log(`web listening on ${PORT}, backend ${BACKEND_URL || '(unset)'}`);
});
