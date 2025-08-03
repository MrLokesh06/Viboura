const express = require("express");
const http = require("http");
const WebSocket = require("ws");
const cors = require("cors");
const multer = require("multer");
const fs = require("fs");
const path = require("path");

const app = express();
const server = http.createServer(app);
const wss = new WebSocket.Server({ server, perMessageDeflate: false });


app.use(cors());
app.use(express.json());
app.use(express.static("public"));

const UPLOADS_DIR = path.join(__dirname, "uploads");
if (!fs.existsSync(UPLOADS_DIR)) {
    fs.mkdirSync(UPLOADS_DIR);
}

const storage = multer.diskStorage({
    destination: (req, file, cb) => cb(null, UPLOADS_DIR),
    filename: (req, file, cb) => cb(null, file.originalname),
});

const upload = multer({ storage });

// Store the latest text message
let sharedText = "";

// Handle WebSocket connections
wss.on("connection", (ws) => {
    console.log("New WebSocket connection");

    // Send the latest text message to newly connected clients
    ws.send(JSON.stringify({ type: "text", text: sharedText }));

    ws.on("message", (message) => {
        const data = JSON.parse(message);

        if (data.type === "text") {
            sharedText = data.text;
            // Broadcast text to all clients
            wss.clients.forEach(client => {
                if (client.readyState === WebSocket.OPEN) {
                    client.send(JSON.stringify({ type: "text", text: sharedText }));
                }
            });
        } else if (data.type === "refresh") {
            broadcastFileList();
        }
    });
});

// Upload files
app.post("/upload", upload.array("files"), (req, res) => {
    broadcastFileList();
    res.json({ success: true, message: "Files uploaded successfully!" });
});

// Get list of uploaded files
app.get("/files", (req, res) => {
    fs.readdir(UPLOADS_DIR, (err, files) => {
        if (err) return res.status(500).json({ error: "Failed to read directory" });
        res.json(files);
    });
});

// Download a file
app.get("/download/:filename", (req, res) => {
    const filePath = path.join(UPLOADS_DIR, req.params.filename);
    if (fs.existsSync(filePath)) {
        res.download(filePath);
    } else {
        res.status(404).json({ error: "File not found" });
    }
});

// Delete a file
app.delete("/delete/:filename", (req, res) => {
    const filePath = path.join(UPLOADS_DIR, req.params.filename);
    if (fs.existsSync(filePath)) {
        fs.unlinkSync(filePath);
        broadcastFileList();
        res.json({ success: true, message: "File deleted successfully!" });
    } else {
        res.status(404).json({ error: "File not found" });
    }
});

// Broadcast updated file list to all WebSocket clients
function broadcastFileList() {
    fs.readdir(UPLOADS_DIR, (err, files) => {
        if (!err) {
            wss.clients.forEach(client => {
                if (client.readyState === WebSocket.OPEN) {
                    client.send(JSON.stringify({ type: "files", files }));
                }
            });
        }
    });
}

// Run server
const PORT = process.env.PORT || 5000;
server.listen(PORT, "0.0.0.0", () => {
    console.log(`🚀 Server running on port ${PORT}`);
});
