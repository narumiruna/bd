import { spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync } from "node:fs";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { StringEnum } from "@earendil-works/pi-ai";
import { type ExtensionAPI, truncateHead } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

const root = fileURLToPath(new URL("../../", import.meta.url));
const keys = {
	Enter: "\r", Esc: "\x1b", Tab: "\t", Backspace: "\x7f", Delete: "\x1b[3~",
	Up: "\x1b[A", Down: "\x1b[B", Right: "\x1b[C", Left: "\x1b[D",
	Home: "\x1b[H", End: "\x1b[F", PgUp: "\x1b[5~", PgDn: "\x1b[6~",
	"Ctrl+C": "\x03", "Ctrl+D": "\x04", "Ctrl+O": "\x0f", "Ctrl+U": "\x15",
	"Alt+Enter": "\x1b\r", "Alt+Up": "\x1b[1;3A", "Shift+Enter": "\x1b[13;2u",
};

function launch() {
	if (!existsSync(`${root}bin/bd`)) throw new Error("Build bd first: blood build bd.main -o bin/bd");
	const child = spawn("uv", ["run", "--no-project", "scripts/bd-debug.py"], { cwd: root, detached: true });
	const lines = createInterface({ input: child.stdout });
	const exited = new AbortController();
	let diagnostic = "";
	child.stderr.on("data", chunk => { diagnostic = (diagnostic + chunk).slice(-2048); });
	child.on("error", error => { diagnostic = error.message; });
	child.stdin.on("error", error => { diagnostic ||= error.message; });
	const closed = new Promise<void>(resolve => child.once("close", () => {
		exited.abort(new Error(diagnostic || "bd debug driver exited unexpectedly."));
		resolve();
	}));

	return {
		async request(command: object, cancel?: AbortSignal) {
			const signal = AbortSignal.any([exited.signal, AbortSignal.timeout(30_000), ...(cancel ? [cancel] : [])]);
			signal.throwIfAborted();
			const next = once(lines, "line", { signal });
			child.stdin.write(JSON.stringify(command) + "\n");
			const [line] = await next.catch(error => { throw signal.reason ?? error; });
			return JSON.parse(line) as { text: string; error?: boolean; exited?: boolean };
		},
		async close() {
			// EOF normally removes the temporary home. Kill the uv process group only if stuck.
			child.stdin.end();
			const timeout = setTimeout(() => {
				if (child.pid) {
					try { process.kill(-child.pid, "SIGKILL"); } catch { /* already exited */ }
				}
			}, 1500);
			await closed;
			clearTimeout(timeout);
		},
	};
}

export default function (pi: ExtensionAPI) {
	let session: ReturnType<typeof launch> | undefined;
	let pending = false;
	const stop = async () => {
		const active = session;
		session = undefined;
		await active?.close();
	};
	pi.on("session_shutdown", stop);
	pi.on("session_tree", stop);

	pi.registerTool({
		name: "bd_debug",
		label: "Debug bd",
		promptSnippet: "Drive the local bin/bd TUI in a disposable offline terminal",
		description: "Start the real bin/bd with an empty project, dummy login and no network. " +
			"Send input, inspect the screen, resize, supply a mock reply to a pending prompt, read the last 20 debug events or stop. " +
			"Screens show columns x rows, OSC 7501 state and 1-based cursor column,row. Results capped at 50 KiB. Never enter real secrets.",
		executionMode: "sequential",
		parameters: Type.Object({
			action: StringEnum(["start", "screen", "send", "resize", "reply", "log", "stop"] as const),
			text: Type.Optional(Type.String({
				maxLength: 8192,
				description: "For send: type before keys, without automatic Enter. For reply: mock assistant text.",
			})),
			keys: Type.Optional(Type.Array(Type.Unsafe<keyof typeof keys>(StringEnum(Object.keys(keys))), { maxItems: 64 })),
			cols: Type.Optional(Type.Integer({ minimum: 1, maximum: 240 })),
			rows: Type.Optional(Type.Integer({ minimum: 1, maximum: 100 })),
			waitFor: Type.Optional(Type.String({ maxLength: 256, description: "Wait up to 3 seconds for this substring on the resulting screen." })),
		}),
		async execute(_id, args, signal) {
			if (pending) throw new Error("Wait for the previous bd_debug action to finish.");
			const { action, cols, rows } = args;
			if (action === "stop") {
				await stop();
				return { content: [{ type: "text", text: "bd stopped." }], details: undefined };
			}
			if (action === "start") {
				if (session) throw new Error("bd already started. Use screen or stop first.");
				session = launch();
			}
			if (!session) throw new Error("Use bd_debug start first.");
			if (action === "resize" && (!cols || !rows)) throw new Error("resize requires cols and rows.");
			let text = args.text ?? "";
			if (action === "send") text += (args.keys ?? []).map(key => keys[key]).join("");
			if ((action === "send" || action === "reply") && !text) throw new Error(`Missing ${action} input.`);
			pending = true;
			try {
				const result = await session.request({ action, text, cols, rows, waitFor: args.waitFor }, signal);
				if (result.exited) await stop();
				const output = truncateHead(result.text);
				const content = output.content + (output.truncated ? "\n[Truncated. Resize to a smaller screen.]" : "");
				return { content: [{ type: "text", text: content }], details: undefined, isError: result.error };
			} catch (error) {
				await stop();
				throw error;
			} finally {
				pending = false;
			}
		},
	});
}
