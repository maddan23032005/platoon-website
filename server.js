const WebSocket = require('ws');
const http = require('http');
const fs = require('fs');
const path = require('path');

// Render will set the PORT environment variable automatically.
const port = process.env.PORT || 8080;

// Create an HTTP server to serve the website files
const server = http.createServer((req, res) => {
    // --- Static File Serving for Frontend ---
    let filePath = path.join(__dirname, req.url === '/' ? 'index.html' : req.url);
    let extname = String(path.extname(filePath)).toLowerCase();
    let mimeTypes = {
        '.html': 'text/html',
        '.js': 'text/javascript',
        '.css': 'text/css',
        '.json': 'application/json',
        '.png': 'image/png',
        '.jpg': 'image/jpg',
        '.mp4': 'video/mp4',
        '.mp3': 'audio/mpeg',
    };
    let contentType = mimeTypes[extname] || 'application/octet-stream';

    fs.readFile(filePath, (error, content) => {
        if (error) {
            if(error.code == 'ENOENT') {
                res.writeHead(404, { 'Content-Type': 'text/html' });
                res.end('<h1>404 Not Found</h1>', 'utf-8');
            } else {
                res.writeHead(500);
                res.end('Server Error: ' + error.code);
            }
        } else {
            res.writeHead(200, { 'Content-Type': contentType });
            res.end(content, 'utf-8');
        }
    });
});

// Attach the WebSocket server
const wss = new WebSocket.Server({ server });

// This function will handle all incoming data from CARLA
const handleCarlaData = (req, res) => {
    // Set CORS headers for the data endpoint
    res.setHeader('Access-Control-Allow-Origin', '*');
    res.setHeader('Access-Control-Allow-Methods', 'POST, OPTIONS');
    res.setHeader('Access-Control-Allow-Headers', 'Content-Type');

    if (req.method === 'OPTIONS') {
        res.writeHead(200);
        res.end();
        return;
    }

    let body = '';
    req.on('data', chunk => { body += chunk.toString(); });
    req.on('end', () => {
        try {
            const receivedData = JSON.parse(body);
            // EFFICIENT CHANGE: Broadcast the entire batch of vehicle data at once.
            if (receivedData.vehicles && Array.isArray(receivedData.vehicles)) {
                console.log(`[Server] Broadcasting data for ${receivedData.vehicles.length} vehicles.`);
                const message = JSON.stringify(receivedData); // The whole package
                wss.clients.forEach(client => {
                    if (client.readyState === WebSocket.OPEN) {
                        client.send(message);
                    }
                });
            }
            res.writeHead(200, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({ status: 'success' }));
        } catch (e) {
            console.error("[Server] Error parsing incoming data:", e);
            res.writeHead(400, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({ status: 'error', message: 'Invalid JSON' }));
        }
    });
};

// Listen for HTTP requests and check if it's our data endpoint
server.on('request', (req, res) => {
    if (req.method === 'POST' && req.url === '/data') {
        handleCarlaData(req, res);
    }
});

wss.on('connection', ws => {
    console.log(`[Server] Dashboard client connected. Total clients: ${wss.clients.size}`);
    ws.send(JSON.stringify({ type: 'welcome', message: 'Connected to Vehicle Platooning Server' }));
    ws.on('close', () => {
        console.log(`[Server] Dashboard client disconnected. Total clients: ${wss.clients.size - 1}`);
    });
    ws.on('error', (error) => {
        console.error('[Server] WebSocket error:', error);
    });
});

server.listen(port, () => {
    console.log(`[Server] HTTP and WebSocket server started on port ${port}`);
});