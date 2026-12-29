// Load with pi -ne -e ./scripts/bd-debug-smoke.js --offline --no-session -p /bd-debug-smoke
import assert from "node:assert/strict";
import register from "../.pi/extensions/bd-debug.ts";

export default function (pi) {
	// Use the registered tool directly instead of asking a live model to call it.
	let debug;
	register({
		...pi,
		registerTool(tool) {
			debug = tool;
			pi.registerTool(tool);
		},
	});
	pi.registerCommand("bd-debug-smoke", {
		description: "Exercise the bd_debug extension without a provider",
		async handler() {
			async function call(action, args = {}, signal) {
				const result = await debug.execute("test", { action, ...args }, signal);
				const text = result.content[0].text;
				if (result.isError) throw new Error(text);
				assert(!text.includes("\x1b"));
				return text;
			}
			try {
				assert(pi.getActiveTools().includes("bd_debug"));
				await assert.rejects(call("screen"), /start first/);
				assert.match(await call("start"), /Ask bd to work/);
				assert.match(await call("send", { text: "/help", keys: ["Enter"] }), /bd help/);
				assert.match(await call("resize", { cols: 42, rows: 12 }), /^bd 42x12/);
				assert.match(await call("screen"), /↑↓ scroll .*Esc back/);
				await call("send", { keys: ["Esc"] });
				assert.match(await call("send", { text: "你好 👩‍💻 test", keys: ["Enter"] }), /working.*你好 👩‍💻 test/s);
				assert.match(await call("reply", { text: "**收到**", waitFor: "收到" }), /done.*收到/s);
				assert.match(await call("log"), /model\.finish/);
				await call("send", { text: "/new", keys: ["Enter"] });
				await call("resize", { cols: 80, rows: 12 });
				await call("send", { text: "/resume", keys: ["Enter"], waitFor: "Type to filter" });
				const picker = await call("send", { keys: ["Tab"] });
				assert.match(picker, /→ 你好 👩‍💻 test +project  \d{4}-\d\d-\d\d \d\d:\d\dZ/);
				await call("send", { keys: ["Esc"] });
				await call("send", { text: "cancel me", keys: ["Enter"] });
				await call("send", { keys: ["Esc"], waitFor: "Stopped" });
				await assert.rejects(call("reply", { text: "too late" }), /No mock request/);
				await call("stop");
				assert.doesNotMatch(await call("start"), /你好/);
				const abort = new AbortController();
				const waiting = call("screen", { waitFor: "never here" }, abort.signal);
				abort.abort();
				await assert.rejects(waiting, { name: "AbortError" });
				await assert.rejects(call("screen"), /start first/);
				await call("start");
				assert.match(await call("send", { keys: ["Ctrl+D"] }), /bd exited \(0\)/);
				console.log("bd_debug: screen, input, resize, mock reply, logs, cancellation and restart passed");
			} catch (error) {
				process.exitCode = 1;
				throw error;
			} finally {
				await call("stop");
			}
		},
	});
}
