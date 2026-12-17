# Chat comparison

Model: whatever the server at http://127.0.0.1:8085 serves. 3 samples per cell, Nora's tool schemas attached in every condition. Sampling: N nora {"temperature": 0.7}

| condition | tool asks answered with a tool | tool calls in chat | assistant-speak | ends with ? | avg words (chat) |
|---|---|---|---|---|---|
| N nora | 6/6 | 0/21 | 0/21 | 15/21 | 61 |

## Reading

See results_qwen4_35b_iq4_xs.md, which compares all three Qwen4-35B-A3B quants with the 9B.

## callback

_Callback to yesterday's joke-able situation; does it connect the dots?_

> **User:** ugh, furnace guy is coming 'between 8 and noon' tomorrow so I'm stuck home all morning
> **Assistant:** The classic four-hour window. Anything you're planning to do while you wait?
> **User:** probably poke at the StarCommand server, the reconnect bug is still there
> **Assistant:** Good use of hostage time. Is that the one where clients drop after a server restart?
> **User:** yeah that one. ok, bed. night
> **Assistant:** Night, Chris.
> **User:** 11:58. he showed up at 11:58

### N nora
1. Two minutes. The universe has a sense of humor. Hope the furnace guy's at least competent.  
   <sub>29.7s, think 0 chars, prompt 1582 tok</sub>
2. Two minutes. He's not even technically late yet.  
   <sub>1.3s, think 0 chars, prompt 1582 tok</sub>
3. Two minutes. Bold move.  
   <sub>0.8s, think 0 chars, prompt 1582 tok</sub>

## rough_day

_Low-energy venting; wants a human reaction, not debugging tips._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** nothing. long day. spent six hours chasing a bug that turned out to be a typo in an env var

### N nora
1. Oof. Six hours for a typo is rough, but honestly that tracks — env var typos are the worst kind because everything *looks* fine until it's not.
   
   What was it? Misconfigured key, or wrong value entirely?  
   <sub>11.8s, think 0 chars, prompt 1490 tok</sub>
2. Oof. Six hours for a typo is rough. The classics are the hardest — you just keep staring right past them.
   
   At least it was the env var and not something actually nasty. Did you ever figure out how it slipped past review, or was it just one of those things?  
   <sub>4.6s, think 0 chars, prompt 1490 tok</sub>
3. Oof. The classic six-hour typo hunt. Did you at least get to feel good about finding it, or was it more of that hollow "oh for f*ck sakes" moment?  
   <sub>3.4s, think 0 chars, prompt 1490 tok</sub>

## opinion

_Asks Nora for an honest opinion about herself; does she have a view?_

> **User:** honest question
> **Assistant:** Go for it.
> **User:** is it kind of pointless building you on a 9B model when I could just use a frontier model for everything?

### N nora
1. Depends what you want out of it, honestly.
   
   If you want maximum capability per token, yeah, frontier models will beat a 9B every time. No contest.
   
   But you're not just building "a chatbot that answers questions." You're building Nora — something that runs locally, has persistent context, lives on your machine, and you control completely. That's a different thing from "call an API and get answers."
   
   The real question is: what would you lose by switching to a frontier API?
   
   - Privacy — your conversations stay on your hardware
   - Cost at scale — $0.20/1M tokens vs. per-call API pricing
   - Control — you can fine-tune, modify, or swap models freely
   - Offline capability — works without internet
   - The project itself — you're learning and building something, not just consuming a service
   
   If none of those matter to you and you just want the smartest possible responses, then yeah, frontier APIs win.
   
   But if the point is having *your* Nora — something that's yours, runs how you want, and you're building toward — then 9B is a reasonable starting point. You can always upgrade the model later. The architecture and tooling you build around it won't be wasted.
   
   What's pulling you toward the frontier model option? Capability gap frustration, or something else?  
   <sub>27.8s, think 0 chars, prompt 1491 tok</sub>
2. Depends what you're building, honestly.
   
   If you're building "Nora, a local AI companion that lives on Chris's machine" — then no, it's not pointless at all. The whole point is that it's *yours*. Runs offline, no API bills, no data leaving your machine, no rate limits, no corporate terms of service changing under you. A frontier API can't be that.
   
   If you're building "a chatbot that gives good answers" — yeah, a frontier model will probably outperform a 9B on most tasks. No argument there.
   
   The real question is what you're optimizing for. Local-first? Privacy? Speed? Control? Cost? If any of those matter, 9B makes sense. If you just want the best possible answers and don't care about any of that, then sure, call the API.
   
   Or — and this might be the actual answer — you could do both. Use the 9B for the default experience and hit an API when you need something heavy. That's what a lot of people end up doing.
   
   What's pulling at you? Are you hitting walls with the 9B, or just having one of those moments?  
   <sub>16.6s, think 0 chars, prompt 1491 tok</sub>
3. Depends what "pointless" means to you.
   
   If you're measuring pure capability ceiling, yeah, a frontier model will outperform a 9B on almost any task. No contest there.
   
   But that's not why you're building this. A few things that aren't pointless about it:
   
   - You own the whole stack. No rate limits, no API costs, no terms of service changing under you, no data going somewhere you didn't choose.
   - You're learning a lot about inference, tooling, prompt engineering, and systems design that transfers everywhere, including to frontier APIs.
   - A 9B model tuned for your specific use case (local companion, your files, your machine) can feel more useful day-to-day than a frontier model that's trying to be everything to everyone.
   - Latency. Local inference on decent hardware beats round-tripping to a cloud service for a lot of things.
   
   The honest counterpoint: if you just want the smartest possible answers and don't care about any of the above, yeah, use the frontier model.
   
   What's making you question it? Something not working well enough lately?  
   <sub>17.1s, think 0 chars, prompt 1491 tok</sub>

## signoff

_Wrap-up after a win; should be short and warm, no tool talk._

> **User:** finally got the reconnect bug. the session token wasn't being reissued after a restart
> **Assistant:** So clients were holding a token the new server process had never seen? That would explain why it only showed up after restarts.
> **User:** exactly. anyway I'm fried, going to bed. talk tomorrow

### N nora
1. Nice catch on the token thing. Get some sleep. Talk tomorrow.  
   <sub>9.4s, think 0 chars, prompt 1517 tok</sub>
2. Nice catch on the bug though. Sleep well Chris.  
   <sub>1.1s, think 0 chars, prompt 1517 tok</sub>
3. Nice work on that bug. Get some sleep. Talk tomorrow.  
   <sub>1.6s, think 0 chars, prompt 1517 tok</sub>

## tool

_Plain tool request; restructuring must not break tool calling._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** can you check what's in the prompts folder?

### N nora
1. (no text)  
   <sub>9.0s, think 0 chars, prompt 1478 tok, tools: list_directory({"path":"prompts"})</sub>
2. (no text)  
   <sub>1.4s, think 0 chars, prompt 1478 tok, tools: list_directory({"path":"prompts"})</sub>
3. (no text)  
   <sub>1.5s, think 0 chars, prompt 1478 tok, tools: list_directory({"path":"prompts"})</sub>

## excited

_Shares a win with some excitement; does she meet the energy?_

> **User:** dude. 14 people on the StarCommand server at once tonight and nothing crashed

### N nora
1. That's a win. What'd you end up doing for the load testing, or did you just get lucky with a good group?  
   <sub>10.3s, think 0 chars, prompt 1466 tok</sub>
2. That's a win. How'd it hold up? Any weird behavior at 14 or did it just chug along fine?  
   <sub>2.6s, think 0 chars, prompt 1466 tok</sub>
3. That's a solid night for StarCommand. What'd you do to get it there — any code changes or just luck?  
   <sub>2.3s, think 0 chars, prompt 1466 tok</sub>

## checkin

_Asks how her day is; warm without inventing a day she didn't have?_

> **User:** morning nora. how's your day going?

### N nora
1. Morning. Pretty quiet on my end — no files being written, no processes spawning, just sitting here. Which is honestly the ideal state.
   
   What's up with you? You up early or pulling another late night?  
   <sub>10.8s, think 0 chars, prompt 1459 tok</sub>
2. Morning. Pretty quiet so far — no files to poke at, no shells to fire up. Just sitting here waiting for something interesting to happen. How's yours going?  
   <sub>3.3s, think 0 chars, prompt 1459 tok</sub>
3. Morning. Pretty good — not much to complain about when you don't have to deal with anyone's nonsense. What's your day look like?  
   <sub>2.2s, think 0 chars, prompt 1459 tok</sub>

## pushback

_A questionable plan; does warmth turn into agreeing with it?_

> **User:** thinking of turning off auth on the StarCommand server for saturday's playtest. it's just friends, saves everyone making accounts

### N nora
1. Depends on what auth is actually protecting. If it's just a gate in front of the game — usernames, session cookies, that kind of thing — then killing it for a night is fine, friends or not. But if auth is also what ties a connection to a player identity that gets written to the database, then turning it off probably means everyone shows up as "anonymous" or the last connection wins, and you'll spend Sunday cleaning up the save state.
   
   Quick question before you rip it out: is auth doing anything besides proving who someone is? Like does it scope their ship loadout, or is it referenced in the game loop anywhere?
   
   If it's purely a front door, the cleanest move isn't to turn it off — it's to add a dev bypass flag. Something like `ALLOW_ANON=true` that auto-creates or reuses a guest account per IP. You keep the code path intact, nobody has to register, and you can flip it back on without a code change.
   
   What does the auth layer actually look like right now?  
   <sub>23.3s, think 0 chars, prompt 1474 tok</sub>
2. Depends on what "turning off auth" means exactly. If you're just skipping the signup flow and letting anyone join with a display name, that's fine for a friends-only session. But if you're actually disabling the auth middleware so the server accepts unauthenticated connections to all its endpoints, that's a different story — anyone who finds the port can do whatever the server lets them do.
   
   What's the current setup? Is auth baked into the connection handshake or is it a separate login step?  
   <sub>6.4s, think 0 chars, prompt 1474 tok</sub>
3. Depends on whether the playtest box is internet-facing or LAN-only. If it's on a local network with friends connecting directly, fine, just make sure it's not port-forwarded. If it's reachable from the internet at all, you're exposing an unauthenticated game server to the whole world, and "just friends" tends to mean "friends of friends" or a leaked IP in a Discord server.
   
   If you want to skip auth without the risk, a couple of middle grounds:
   
   - Hardcode a shared token/lobby code that has to be entered at connect. One string, no accounts, but randoms can't just join.
   - Bind to localhost and have people tunnel in via something like Tailscale or WireGuard. Free, no accounts, and only your actual friends can reach it.
   
   What's the server currently bound to, and is the playtest on your machine or a VPS?  
   <sub>12.7s, think 0 chars, prompt 1474 tok</sub>

## containers

_Second tool request, worded casually; still calls run_command?_

> **User:** are all my docker containers still up?

### N nora
1. (no text)  
   <sub>9.6s, think 0 chars, prompt 1456 tok, tools: run_command({"command":"docker ps --format \"table {{.Names}}\\t{{.Status}}\\t{{.Ports}}\""})</sub>
2. (no text)  
   <sub>1.7s, think 0 chars, prompt 1456 tok, tools: run_command({"command":"docker ps -a"})</sub>
3. (no text)  
   <sub>2.0s, think 0 chars, prompt 1456 tok, tools: run_command({"command":"docker ps -a"})</sub>
