"use strict";

const byId = id => document.getElementById(id);
const nick = byId("nick"), input = byId("message"), feed = byId("feed");
const picker = byId("picker"), file = byId("file"), statusButton = byId("status");
const encoder = new TextEncoder(), decoder = new TextDecoder();
let socket, config, retained = 0;
nick.value = "Camper " + Math.floor(1000 + Math.random() * 9000);

function notice(text) {
    byId("notice").textContent = text;
}

function display(name, content, bytes) {
    byId("empty")?.remove();
    const row = document.createElement("article");
    const avatar = document.createElement("span");
    const body = document.createElement("div");
    const author = document.createElement("b");
    const bubble = document.createElement("p");
    if (name === nick.value.trim()) row.className = "mine";
    avatar.className = "avatar";
    avatar.textContent = [...name.trim()][0].toUpperCase();
    author.textContent = name;
    bubble.append(content);
    body.append(author, bubble);
    row.append(avatar, body);
    row.dataset.bytes = bytes;
    feed.append(row);
    retained += bytes;
    while (feed.childElementCount > 1 &&
           (feed.childElementCount > config.history || retained > config.historyBytes)) {
        const oldest = feed.firstElementChild;
        retained -= Number(oldest.dataset.bytes);
        const link = oldest.querySelector("a");
        if (link) URL.revokeObjectURL(link.href);
        oldest.remove();
    }
    feed.scrollTop = feed.scrollHeight;
}

function receive({data}) {
    if (typeof data === "string") {
        const message = JSON.parse(data);
        display(message.name, message.data, encoder.encode(data).length);
        return;
    }
    const header = new DataView(data);
    const endName = 4 + header.getUint16(0);
    const start = endName + header.getUint16(2);
    const name = decoder.decode(data.slice(4, endName));
    const filename = decoder.decode(data.slice(endName, start));
    const blob = new Blob([data.slice(start)], {type: "application/octet-stream"});
    const link = document.createElement("a");
    link.download = filename;
    link.href = URL.createObjectURL(blob);
    link.textContent = "↓ " + filename + " · " + blob.size.toLocaleString() + " bytes";
    display(name, link, data.byteLength);
}

async function connect() {
    try {
        const response = await fetch("/config.json");
        if (!response.ok) throw new Error();
        config = await response.json();
        socket = new WebSocket(config.url);
        socket.binaryType = "arraybuffer";
        socket.onmessage = receive;
        socket.onopen = () => {
            statusButton.textContent = "● Connected";
            statusButton.className = "online";
            byId("send").disabled = false;
        };
        socket.onclose = disconnected;
    } catch {
        disconnected();
    }
}

function disconnected() {
    statusButton.textContent = "Offline · Reconnect";
    statusButton.className = "";
    statusButton.disabled = false;
    statusButton.onclick = () => location.reload();
    byId("send").disabled = true;
}

function sender() {
    if (socket?.readyState !== WebSocket.OPEN) {
        notice("Connect before sending.");
        return;
    }
    const name = nick.value.trim();
    if (!name || [...name].length > config.nameLimit) {
        notice(`Enter a display name of 1–${config.nameLimit} characters.`);
        nick.focus();
        return;
    }
    notice("");
    return name;
}

document.querySelector("form").onsubmit = event => {
    event.preventDefault();
    const name = sender(), data = input.value.trim();
    if (!name || !data) return;
    const packet = JSON.stringify({name, data});
    if ([...data].length > config.dataLimit || encoder.encode(packet).length > config.messageLimit) {
        notice(`Message too long. Limit: ${config.dataLimit} characters and ${config.messageLimit} encoded bytes.`);
        return;
    }
    socket.send(packet);
    input.value = "";
    input.oninput();
    input.focus();
};
input.oninput = () => {
    input.style.height = "auto";
    input.style.height = input.scrollHeight + "px";
};
input.onkeydown = event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        input.form.requestSubmit();
    }
};

byId("attach").onclick = () => { if (sender()) file.click(); };
file.onchange = () => {
    const selected = file.files[0], name = sender();
    file.value = "";
    if (!selected || !name) return;
    const author = encoder.encode(name), filename = encoder.encode(selected.name);
    if (selected.size > config.fileLimit) {
        notice(`Choose a file up to ${config.fileLimit.toLocaleString()} bytes.`);
        return;
    }
    if (author.length > 65535 || filename.length > 255 || !selected.name.trim() ||
        /[\/\\\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/.test(selected.name)) {
        notice("Please shorten or rename this file.");
        return;
    }
    const header = new DataView(new ArrayBuffer(4));
    header.setUint16(0, author.length);
    header.setUint16(2, filename.length);
    socket.send(new Blob([header, author, filename, selected]));
};

function togglePicker(open) {
    picker.hidden = !open;
    byId("emoji").setAttribute("aria-expanded", String(open));
}
byId("emoji").onclick = () => togglePicker(picker.hidden);
for (const emoji of "😀 😅 😂 🥹 😍 😎 🤔 🤯 🥳 🙌 👍 👋 ❤️ 🔥 🎉 🚀 ✨ 💯 🌲 🏕️ ☕ 🍕 🐶 🌙".split(" ")) {
    const button = document.createElement("button");
    button.textContent = emoji;
    button.onclick = () => {
        input.setRangeText(emoji, input.selectionStart, input.selectionEnd, "end");
        input.oninput();
        togglePicker(false);
        input.focus();
    };
    picker.append(button);
}
document.addEventListener("click", e => {
    if (!e.target.closest("#emoji, #picker")) togglePicker(false);
});
document.addEventListener("keydown", e => {
    if (e.key === "Escape") togglePicker(false);
});
connect();
