// Load with pi -ne -e ./scripts/bd-debug-smoke.js --offline --no-session -p /bd-debug-smoke
import assert from "node:assert/strict";
import { Check } from "typebox/value";
import register from "../.pi/extensions/bd-debug.ts";

const narrow = { cols: 42, rows: 12 };

function checkParameters(parameters) {
	for (const waitFor of [
		{}, { typo: "done" }, { contains: "" }, { status: "ready" },
		{ cursor: { col: 0, row: 1 } }, { pendingReplies: -1 }, { stableMs: 3000 },
	]) {
		assert(!Check(parameters, { action: "screen", waitFor }));
	}
	assert(!Check(parameters, { action: "reply", outcome: "unknown" }));
}

async function checkSnapshots(call, diff) {
	assert.match(await call("start", narrow), /^bd 42x12 \| idle \| cursor 3,11\n.*Ask bd to work/s);
	await call("resize", { ...narrow, waitFor: { stableMs: 80 } });
	const unchanged = await diff();
	assert.deepEqual(unchanged.changes, []);
	assert.equal(unchanged.truncated, false);

	await call("send", { text: "你好 👩‍💻", waitFor: { contains: "你好 👩‍💻", cursor: { col: 10, row: 11 } } });
	const draft = await diff();
	assert.deepEqual(draft.cursor, { before: { col: 3, row: 11 }, after: { col: 10, row: 11 } });
	assert.match(draft.changes.find(change => change.row === 11).after, /你好 👩‍💻/);
	assert.deepEqual(await diff(), draft);
	await call("baseline");
	await call("send", { keys: ["Left"] });
	assert.deepEqual(await diff(), { ...unchanged, cursor: { before: { col: 10, row: 11 }, after: { col: 8, row: 11 } } });
	await call("send", { keys: ["Ctrl+C"] });

	const help = await call("send", { text: "/help", keys: ["Enter"], waitFor: { contains: "bd help", cursor: "hidden" } });
	assert.match(help, /↑↓ scroll .*Esc back/);
	const started = performance.now();
	await call("baseline", { waitFor: { absent: "42x12", stableMs: 100 } });
	assert(performance.now() - started >= 100);
	await call("send", { keys: ["Esc"], waitFor: { absent: "bd help", status: "idle" } });

	await call("send", { text: "Please say done", keys: ["Enter"], waitFor: { status: "working", pendingReplies: 1 } });
	assert.deepEqual((await diff()).pendingReplies, { before: 0, after: 1 });
	await assert.rejects(
		call("baseline", { waitFor: { status: "done", contains: "done" } }),
		/Timed out.*\nbd 42x12 \| working .*Please say done/s,
	);
	const answer = await call("reply", { text: "**done**", waitFor: { status: "done", pendingReplies: 0, absent: "Esc stop" } });
	assert.match(answer, /\ndone\n/);
	const completed = await diff({ waitFor: "bd 42x12 | done" });
	assert.deepEqual(completed.status, { before: "idle", after: "done" });
	assert(completed.changes.some(change => change.before?.includes("Esc back")));

	await call("stop");
	assert.match(await call("start"), /^bd 110x24 .*Ask bd to work/s);
	assert.deepEqual(await diff(), unchanged);
}

async function checkRetries(call) {
	await assert.rejects(call("send", { outcome: "http429" }), /only valid for reply/);
	for (const status of [429, 500]) {
		await call("send", { text: "Try again", keys: ["Enter"], waitFor: { pendingReplies: 1 } });
		const outcome = `http${status}`;
		await assert.rejects(call("reply", { text: "invalid", outcome }), /do not accept text/);
		const retry = await call("reply", { outcome, waitFor: { status: "working", pendingReplies: 0, contains: `HTTP ${status}` } });
		assert.match(retry, /Retry 1\/3/);
		const events = (await call("log")).split("\n").map(line => JSON.parse(line));
		const failure = events.findLast(event => event.event === "model.finish");
		assert.equal(failure.status, status);
		assert.equal(failure.retry_after_ms, 2000);
		if (status === 429) {
			await call("screen", { waitFor: { pendingReplies: 1 } });
			await call("reply", { text: "Recovered", waitFor: { status: "done", contains: "Recovered" } });
		} else {
			await call("send", { keys: ["Esc"], waitFor: { status: "idle", pendingReplies: 0, contains: "Stopped" } });
			await assert.rejects(call("reply", { outcome }), /No mock request/);
		}
	}
}

async function checkSummaryCancellation(call) {
	const ask = text => call("send", { text, keys: ["Enter"], waitFor: { pendingReplies: 1 } });
	await ask("First turn");
	await call("reply", { text: "First answer", waitFor: { status: "done" } });
	await ask("/compact");
	await call("send", { text: "/new", keys: ["Enter"], waitFor: { status: "idle", pendingReplies: 0 } });
	await assert.rejects(call("reply", { outcome: "http429" }), /No mock request/);
	await ask("Second turn");
	await call("reply", { text: "Second answer", waitFor: { status: "done" } });
	await ask("/compact");
	await call("send", { text: "Foreground", keys: ["Enter"], waitFor: { pendingReplies: 2 } });
	await call("reply", { text: "New answer", waitFor: { pendingReplies: 1, contains: "New answer" } });
	await call("reply", { text: "Summary", waitFor: { pendingReplies: 0, contains: "Context compacted" } });
}

async function checkLargeDiff(call, diff) {
	await call("resize", { cols: 240, rows: 100 });
	for (const tile of ["🟧", "🟦"]) {
		await call("send", { text: "Tiles", keys: ["Enter"], waitFor: { pendingReplies: 1 } });
		const text = (tile.repeat(110) + "\n").repeat(72);
		await call("reply", { text, waitFor: { status: "done", contains: tile } });
		if (tile === "🟧") await call("baseline");
	}
	const result = await diff();
	assert(result.truncated);
	assert(result.changes.some(change => change.after.includes("🟦")));
}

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
				const input = { action, ...args };
				assert(Check(debug.parameters, input), `Invalid ${action} arguments`);
				const result = await debug.execute("test", input, signal);
				const text = result.content[0].text;
				assert(!text.includes("\x1b"));
				assert(Buffer.byteLength(text) <= 50 * 1024);
				if (result.isError) throw new Error(text);
				return text;
			}
			try {
				assert(pi.getActiveTools().includes("bd_debug"));
				checkParameters(debug.parameters);
				await assert.rejects(call("screen"), /start first/);
				const diff = async args => JSON.parse(await call("diff", args));
				await checkSnapshots(call, diff);
				assert.match(await call("send", { text: "/help", keys: ["Enter"] }), /bd help/);
				const resizedHelp = await call("resize", { ...narrow, waitFor: { status: "idle", cursor: "hidden" } });
				assert.match(resizedHelp, /^bd 42x12 .*\nbd help/);
				assert.match(await call("screen"), /↑↓ scroll .*Esc back/);
				const resized = await diff();
				assert.deepEqual(resized.dimensions, { before: { cols: 110, rows: 24 }, after: narrow });
				assert(resized.changes.some(change => change.before === "" && change.after === null));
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
				await call("send", { text: "cancel me", keys: ["Enter"], waitFor: { pendingReplies: 1 } });
				await call("send", { keys: ["Esc"], waitFor: { status: "idle", pendingReplies: 0, contains: "Stopped" } });
				await assert.rejects(call("reply", { text: "too late" }), /No mock request/);
				await call("stop");
				assert.doesNotMatch(await call("start"), /你好/);
				await checkRetries(call);
				await checkSummaryCancellation(call);
				await checkLargeDiff(call, diff);
				const abort = new AbortController();
				const waiting = call("screen", { waitFor: "never here" }, abort.signal);
				abort.abort();
				await assert.rejects(waiting, { name: "AbortError" });
				await assert.rejects(call("screen"), /start first/);
				await call("start");
				assert.match(await call("send", { keys: ["Ctrl+D"] }), /bd exited \(0\)/);
				console.log("bd_debug: startup size, waits, diffs, input, resize, mock replies, retries, logs, cancellation and restart passed");
			} catch (error) {
				process.exitCode = 1;
				throw error;
			} finally {
				await call("stop");
			}
		},
	});
}
