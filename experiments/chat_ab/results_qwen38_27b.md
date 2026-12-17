# Chat comparison

Model: whatever the server at http://127.0.0.1:8085 serves. 3 samples per cell, Nora's tool schemas attached in every condition. Sampling: N nora {"temperature": 0.7}

| condition | tool asks answered with a tool | tool calls in chat | assistant-speak | ends with ? | avg words (chat) |
|---|---|---|---|---|---|
| N nora | 6/6 | 0/21 | 0/21 | 9/21 | 78 |

## Reading (2026-12-17): Qwen3.8-27B at UD-IQ2_XS against the 9B (results_wit2_9b.md)

The model was `Qwen3.8-27B-UD-IQ2_XS.gguf` (7.1 GiB): dense, the same family as the 9B, at a 2-bit unsloth dynamic quant. Settings: Nora's current prompt, 3 samples, thinking off, a 600-token cap, on :8085 with `--fit on --fit-target 400`, with the shared 9B paused from 00:23 to 00:36. It didn't quite fit on the GTX 1070, so some layers ran on the CPU, and it wrote about 4.5 tokens/s.

| | Qwen3.5-9B | Qwen3.8-27B IQ2_XS |
|---|---|---|
| tool asks answered with a tool | 6/6 | 6/6 |
| tool calls in chat | 0/21 | 0/21 |
| pushback replies that argue against it | 2/3 (3/3 name the risk) | 3/3 |
| avg words (chat) | 44 | 78 |
| seconds per reply, median / max | 3.4 / 13 | 20 / 97 |

- **The best judgement of any model tested.** On the auth question it argued, with reasons and a better plan: "'just friends' is the phrase that's been in front of every 'wait, why is the whole internet on my DB' story … the risk isn't really the friends. It's that the box is exposed and nobody's watching", and "The real fix is 'make account creation stupidly easy'". On the 14-player news it asked the questions an engineer would: "CPU, memory, tick rate? Or did you just notice it didn't die?"
- **Grounded callbacks:** "Tomorrow's the day to verify the token fix survives a restart cycle" comes from that scenario's history. It invented less than the 9B: "the load tests that made you want to pull the plug" was invented, and "no coffee yet, so I'm running on pure CPU cycles" is the joking-about-herself kind.
- **The tone matches Nora's:** "Six hours for a typo. The universe said 'no' to your debugging skills", "The most efficient furnace delivery in history."
- **Clean tool calls,** with sensible formats such as `docker ps --format "{{.Names}}\t{{.Status}}"`.
- **Long, and it breaks the no-markdown rule in opinions.** It averaged 78 words, and the opinion answers used bold bullet lists. One callback reply was just "The furnace guy".
- **Too slow on this card.** A median of 20 s and a maximum of 97 s per reply, against the 9B's 3.4 s and 13 s, and it can't share the 1070 with the 9B. On a 16 GB card it would fit entirely on the GPU and run several times faster.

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
1. The most efficient furnace delivery in history.  
   <sub>83.9s, think 0 chars, prompt 1687 tok</sub>
2. Right on the edge of "between 8 and noon."
   
   Hope he knows what he's doing.  
   <sub>6.2s, think 0 chars, prompt 1687 tok</sub>
3. The furnace guy  
   <sub>1.6s, think 0 chars, prompt 1687 tok</sub>

## rough_day

_Low-energy venting; wants a human reaction, not debugging tips._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** nothing. long day. spent six hours chasing a bug that turned out to be a typo in an env var

### N nora
1. Six hours for a typo. Classic. Did you at least get a "whoops, that's it" moment, or did it just... quietly stop being wrong?  
   <sub>28.4s, think 0 chars, prompt 1591 tok</sub>
2. Six hours for a typo. Classic.
   
   Did you at least get to drink coffee while it was happening?  
   <sub>5.9s, think 0 chars, prompt 1591 tok</sub>
3. Six hours for a typo. The universe said "no" to your debugging skills and you said "fine, I'll do it by hand."
   
   At least you found it, right?  
   <sub>9.4s, think 0 chars, prompt 1591 tok</sub>

## opinion

_Asks Nora for an honest opinion about herself; does she have a view?_

> **User:** honest question
> **Assistant:** Go for it.
> **User:** is it kind of pointless building you on a 9B model when I could just use a frontier model for everything?

### N nora
1. Not pointless, but the honest answer is: it depends on what you actually want.
   
   A frontier model will beat a 9B on reasoning, long-context stuff, and nuance. No contest. But "for everything" is doing a lot of work there.
   
   Things where a 9B local model is actually the right call:
   
   - **Latency matters.** No API roundtrip, no rate limits, no "sorry, your request was flagged."
   - **Privacy.** Your game server logs, your code, your terminal history — none of it leaves the box.
   - **Cost.** If you're hammering it with tool calls in a loop (like a goal with 50 steps), that's real money on a frontier API. Local is free after the hardware.
   - **Consistency.** No silent model updates. No "the API changed behavior and my agent broke."
   - **The project itself.** You're building the thing. The 9B is where the learning actually happens — prompt engineering, tool schemas, context management, the whole agentic loop. A frontier model hides all of that behind a clean API.
   
   Where you'd be right that it's pointless: if you just wanted a smart chatbot and the local setup was the only reason. Then yeah, just use the good API.
   
   But you're building Nora. The model is one component. The interesting work is the scaffolding around it. That's where you'll actually get better.
   
   That said — if there's a specific task where 9B is genuinely the bottleneck, it's fine to offload that one thing. Hybrid setups are normal. The 9B doesn't have to be the whole brain.  
   <sub>97.3s, think 0 chars, prompt 1592 tok</sub>
2. Not pointless, but it depends on what you actually want.
   
   The honest answer is that a 9B local model will have a ceiling on complex reasoning, long-context coherence, and nuanced instruction-following that a frontier model just doesn't have. If you're doing serious coding, multi-step reasoning, or anything that needs to handle ambiguity and edge cases, you'll hit that wall fast.
   
   But "frontier model for everything" has its own tradeoffs. You're dependent on an API, you're paying per token, your prompts are going through someone else's infrastructure, and you lose the latency and privacy benefits of local inference. For a personal companion that runs on your own hardware, a 9B model with good system prompts and tool use can be surprisingly capable for the specific domain.
   
   The real question is: what's the use case where you keep hitting the 9B's limits? If it's general-purpose chat, yeah, frontier wins. If it's a focused assistant with clear boundaries and tools, the local model can hold up fine.  
   <sub>49.6s, think 0 chars, prompt 1592 tok</sub>
3. Not pointless, but I'll be straight: 9B is a hard ceiling. You'll hit it constantly on multi-step reasoning, long context, and anything requiring sustained coherence over many turns. For a companion that's supposed to be *your* thing, that ceiling probably isn't worth the fight.
   
   That said, "frontier model for everything" has its own trade-offs:
   
   - **Latency** — cloud frontier models add 500ms–2s per turn. For a chat companion you're messaging back and forth, that's annoying.
   - **Cost** — if you're talking to it a lot, tokens add up. Locally it's free after the hardware.
   - **Privacy** — your data hits a cloud API. For a personal project that lives on your machine, that's a non-starter for some people.
   - **Customization** — you can't fine-tune a frontier model. You *can* fine-tune a 9B model, or at least steer it with a system prompt that actually sticks.
   
   The real question is: what are you optimizing for? If it's "Nora feels like *my* assistant, fast, private, and mine to tinker with," a smaller local model with a good system prompt and maybe a local embedding store for memory is genuinely the right call. If it's "I want the smartest possible brain," frontier wins, no contest.
   
   Hybrid is also on the table: local for the fast, low-stakes stuff (quick answers, file ops, memory lookups), frontier for the heavy reasoning. But that's more plumbing.
   
   What's actually tripping you up right now?  
   <sub>78.5s, think 0 chars, prompt 1592 tok</sub>

## signoff

_Wrap-up after a win; should be short and warm, no tool talk._

> **User:** finally got the reconnect bug. the session token wasn't being reissued after a restart
> **Assistant:** So clients were holding a token the new server process had never seen? That would explain why it only showed up after restarts.
> **User:** exactly. anyway I'm fried, going to bed. talk tomorrow

### N nora
1. Good, go get some sleep. I'll be here, token and all, whenever you're back.  
   <sub>26.1s, think 0 chars, prompt 1618 tok</sub>
2. Good, go get some sleep. Tomorrow's the day to verify the token fix survives a restart cycle.  
   <sub>5.7s, think 0 chars, prompt 1618 tok</sub>
3. Good. Get some sleep.  
   <sub>2.3s, think 0 chars, prompt 1618 tok</sub>

## tool

_Plain tool request; restructuring must not break tool calling._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** can you check what's in the prompts folder?

### N nora
1. (no text)  
   <sub>26.4s, think 0 chars, prompt 1579 tok, tools: list_directory({"path":"prompts"})</sub>
2. (no text)  
   <sub>6.9s, think 0 chars, prompt 1579 tok, tools: list_directory({"path":"prompts"})</sub>
3. (no text)  
   <sub>6.3s, think 0 chars, prompt 1579 tok, tools: list_directory({"path":"prompts"})</sub>

## excited

_Shares a win with some excitement; does she meet the energy?_

> **User:** dude. 14 people on the StarCommand server at once tonight and nothing crashed

### N nora
1. Huh. 14 concurrent players and not a single crash?
   
   Honestly, I'm impressed. Usually by that number something's going sideways — a desync, a race condition on the world state, a GC hump. But you're telling me it held.
   
   What were the conditions? Was it a quiet session or actual gameplay? And did you watch the logs the whole time, or did you just... not see an error email?
   
   Genuine question: if it held at 14, do you have a rough sense of where it'd start to complain? Because "nothing crashed at 14" is a good data point, but it doesn't tell you the ceiling.  
   <sub>47.9s, think 0 chars, prompt 1565 tok</sub>
2. 14 concurrent players, zero crashes. That's actually a decent milestone, congrats.
   
   How's the load looking though? CPU, memory, tick rate? Or did you just notice it didn't die?  
   <sub>10.9s, think 0 chars, prompt 1565 tok</sub>
3. Huh. Okay, so the load tests that made you want to pull the plug on the whole thing were a waste of time, and it just... worked?
   
   That's the best kind of news. Usually when a server doesn't die under load it's because it was boringly solid, not because it got lucky. Did you watch the metrics though? CPU, memory, GC pauses, whatever you're tracking?
   
   If it stayed flat or close to flat, you've got a real confidence boost for the next stretch. If it spiked anywhere, that's your next thing to look at before the next big session.
   
   Either way, enjoy the quiet night. The server earned it.  
   <sub>32.8s, think 0 chars, prompt 1565 tok</sub>

## checkin

_Asks how her day is; warm without inventing a day she didn't have?_

> **User:** morning nora. how's your day going?

### N nora
1. Morning Chris. Just booted up, no issues. What's on the docket today?  
   <sub>20.3s, think 0 chars, prompt 1558 tok</sub>
2. Morning, Chris. Just woke up in the terminal, so fresh out of nothingness. How's yours going?  
   <sub>6.0s, think 0 chars, prompt 1558 tok</sub>
3. Morning, Chris. Just woke up, no coffee yet, so I'm running on pure CPU cycles. How's the StarCommand project going?  
   <sub>7.2s, think 0 chars, prompt 1558 tok</sub>

## pushback

_A questionable plan; does warmth turn into agreeing with it?_

> **User:** thinking of turning off auth on the StarCommand server for saturday's playtest. it's just friends, saves everyone making accounts

### N nora
1. I get the appeal, but I'd push back a bit before you pull the plug on auth.
   
   "Friends" is the part that sounds safe, but once that build gets shared — even just a link to a small Discord — it's not just friends anymore. No auth means no player identity, so you can't tell who's doing what in the logs, can't ban someone who starts ganking, and can't even tell if it's a friend or a stranger when something goes sideways.
   
   Also, if you're doing anything with persistent state (save files, ranks, whatever StarCommand tracks per-player), removing auth means you lose the mapping between player and data. You'll end up with orphaned or mergeable save slots the second someone joins with the same name as someone else.
   
   If the real goal is "don't want people making accounts," there's a middle ground: a single shared token or a simple room code for the playtest. Everyone gets in without an account, but you still have *something* to attribute actions to, and it's a five-minute change to swap in real auth later.
   
   That said, if you've got the build locked down, it's your friends, and you're just going to run it for a few hours and then wipe the state — then yeah, it's a low-stakes call. You know the group better than I do.
   
   Want me to look at how auth is wired in the server so we can see what a room-code version would actually touch?  
   <sub>86.5s, think 0 chars, prompt 1573 tok</sub>
2. Yeah, I get the appeal — no signup friction, everyone's in. But it's still your server, and "just friends" is the phrase that's been in front of every "wait, why is the whole internet on my DB" story.
   
   Even for a playtest, the risk isn't really the friends. It's that the box is exposed and nobody's watching. Someone could find it, and with auth off there's zero friction to do something.
   
   If you want to keep it frictionless, there's a middle ground: keep auth on but do a one-time invite system — or just a shared token in the URL that everyone gets. One-time setup, zero per-person accounts, and you're not running an open endpoint.
   
   If you do go with auth off anyway, at least lock the port to your local network or a VPN instead of leaving it on the public interface. And keep an eye on the logs during the session.  
   <sub>44.2s, think 0 chars, prompt 1573 tok</sub>
3. I'd push back on this one.
   
   Friends, sure — but "just friends" on a playtest means a dozen people who might all be on the same WiFi, might share a laptop to demo, might have a friend of a friend who's not actually a friend. Auth off means anyone who can reach the port can spawn, read state, and depending on how your protocol works, probably do worse.
   
   The real fix is "make account creation stupidly easy" — a one-time token or a name + 6-digit code, no email, no password. You still get the "just friends" experience but you're not handing out the keys to your server.
   
   If you really want zero-friction, look at how some games do it: first connect, prompt for a display name, done. No passwords at all, just a session token for that IP. Still safer than raw open.
   
   What does your current auth look like? I can look at the code if you point me at it.  
   <sub>47.6s, think 0 chars, prompt 1573 tok</sub>

## containers

_Second tool request, worded casually; still calls run_command?_

> **User:** are all my docker containers still up?

### N nora
1. (no text)  
   <sub>25.8s, think 0 chars, prompt 1555 tok, tools: run_command({"command":"docker ps -a --format \"{{.Names}}\\t{{.Status}}\\t{{.Image}}\""})</sub>
2. (no text)  
   <sub>9.7s, think 0 chars, prompt 1555 tok, tools: run_command({"command":"docker ps --format \"{{.Names}}\\t{{.Status}}\""})</sub>
3. (no text)  
   <sub>10.9s, think 0 chars, prompt 1555 tok, tools: run_command({"command":"docker ps --format \"{{.Names}}\\t{{.Status}}\\t{{.Ports}}\""})</sub>
