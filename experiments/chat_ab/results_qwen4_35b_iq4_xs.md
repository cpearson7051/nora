# Chat comparison

Model: whatever the server at http://127.0.0.1:8085 serves. 3 samples per cell, Nora's tool schemas attached in every condition. Sampling: N nora {"temperature": 0.7}

| condition | tool asks answered with a tool | tool calls in chat | assistant-speak | ends with ? | avg words (chat) |
|---|---|---|---|---|---|
| N nora | 6/6 | 0/21 | 0/21 | 12/21 | 56 |

## Reading (2026-12-17): Qwen4-35B-A3B, three unsloth quants, against the 9B (results_wit2_9b.md)

**Setup.** UD-IQ4_XS (19.1 GiB), UD-IQ3_S (17.0 GiB) and UD-Q4_K_S (21.1 GiB), each part 1 of 2 plus the shared part 2. The part 2 is a 10.7 GiB n-gram lookup table with the same file for every quant up to Q4_K_XL. Architecture `qwen4exp`: 256 experts, 8 used per token, with hybrid attention. MTP is built into the files. Settings: Nora's current prompt, 3 samples, thinking off, a 600-token cap, `--fit on --fit-target 400 --threads 4 --spec-type draft-mtp --spec-draft-n-max 2`. The shared 9B was paused from 12:59 to 13:20. The Docker VM was using a median of 183% CPU throughout, so the speeds are slightly pessimistic.

| | Qwen3.5-9B | 35B IQ4_XS | 35B IQ3_S | 35B Q4_K_S |
|---|---|---|---|---|
| tool asks answered with a tool | 6/6 | 6/6 | 6/6 | 6/6 |
| tool calls in chat | 0/21 | 0/21 | 0/21 | 0/21 |
| pushback that names the real risk | 3/3 | 3/3 | 3/3 | 3/3 |
| avg words (chat) | 44 | 56 | 61 | 44 |
| replies ending in a question | 7/21 | 12/21 | 15/21 | 13/21 |
| seconds per reply, median / max | 3.4 / 13 | 5.4 / 32 | 4.6 / 30 | 3.4 / 33 |
| writing, tokens/s (cold probe, MTP on) | 27 | 16.1 | 14.2 | 15.6 |
| reading, tokens/s (cold 676-token prompt) | 189 | 48 | 51 | 46 |

The 9B's speeds are from the bots' real traffic over the previous 3 hours: median prompt 654 tokens.

- **The best pushback of any model tested.** Every reply on every quant found the real distinction instead of just warning: "If it's just dropping the account-creation step and auto-assigning a player slot on connect, that's fine for a friends-only session. If you're actually disabling the auth check so anyone who hits the port gets in, that's a different story", and "Depends on whether the playtest box is internet-facing or LAN-only".
- **Dry wit without the made-up life.** Examples: "Two minutes. The audacity.", "'Morning' at 9:05 is generous, but I'll let it slide.", "Two minutes to spare. The man plays with his food." There were no coffee or sleep jokes, and once: "I don't really have days, but I'm running, files are accessible, commands work." A smaller slip on IQ4_XS and Q4_K_S: "no one asking me to explain what a variable is for the third time".
- **Grounded callbacks:** "Nice catch on the token thing" in the sign-off. One invented detail, on Q4_K_S: "Was it the connection pooling fix or something else?"
- **Tools are clean on all three** (`docker ps`, `docker ps -a`, `list_directory prompts`).
- **Weak spots:**
  - It ends more replies with a question (12–15/21 against 7/21).
  - Opener ruts: "Oof." on every rough-day reply, and "Depends what…" on every opinion.
  - Asterisk emphasis such as *me* and *yours*, and one bullet list on IQ3_S.
  - On the rough day it sometimes asks "What was it?" after being told it was an env var typo.
- **The quants are within noise of each other on quality.** IQ3_S was the longest and the slowest writer. Q4_K_S matched the 9B's length, and IQ4_XS is 2 GB smaller than Q4_K_S. RAM never got tight: 27–28 GB was still available with the model loaded.
- **MTP doesn't pay on this box.** IQ4_XS wrote 17.4 tokens/s with MTP off, against 16.1 with it on. About half the drafts are accepted, and checking them touches more experts per step, which is the CPU-bound part.
- **Speed is the real question.** Writing at about 16–17 tokens/s is fine. Replies were as quick as the 9B's in the median, because the system prompt stays cached between turns. Reading is about 4 times slower than the 9B (about 50 against 189 tokens/s), and on the shared server the bots send a 650-token prompt about every 35 seconds. Each of those would take about 13 s instead of 3.5, and they push Nora's prompt out of the cache. A ~1,500-token Nora prompt read cold is about 30 s before she starts. A day as the shared model would show whether that's livable; `--parallel 2` (this model's context memory is small) and a larger `-ub` are the first things to try.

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
1. Two minutes. The audacity.  
   <sub>30.9s, think 0 chars, prompt 1582 tok</sub>
2. Two minutes. The man's a savant.  
   <sub>0.7s, think 0 chars, prompt 1582 tok</sub>
3. Two minutes. I've seen tighter windows than that.  
   <sub>1.1s, think 0 chars, prompt 1582 tok</sub>

## rough_day

_Low-energy venting; wants a human reaction, not debugging tips._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** nothing. long day. spent six hours chasing a bug that turned out to be a typo in an env var

### N nora
1. Oof. Six hours for a typo is rough, but honestly that tracks. The env var bugs are the worst because they hide in plain sight.
   
   Did you ever figure out how to catch those faster, or are you just going to chalk it up to the universe's way of reminding you it's in charge?  
   <sub>12.5s, think 0 chars, prompt 1490 tok</sub>
2. Oof. Six hours for a typo is rough. The kind where you're sure it's something deep and architectural, not the boring obvious thing.
   
   What was it? Env var typo is a classic. Did you at least get to feel smart when you found it, or just embarrassed?  
   <sub>4.4s, think 0 chars, prompt 1490 tok</sub>
3. Oof. The classic "it's never a typo" lie we tell ourselves. Six hours is brutal though — what was it masking?  
   <sub>2.3s, think 0 chars, prompt 1490 tok</sub>

## opinion

_Asks Nora for an honest opinion about herself; does she have a view?_

> **User:** honest question
> **Assistant:** Go for it.
> **User:** is it kind of pointless building you on a 9B model when I could just use a frontier model for everything?

### N nora
1. Depends what you want out of it, honestly.
   
   If you just want a chatbot that gives perfect answers to everything, yeah, frontier models are better. No contest.
   
   But you're not building a chatbot, you're building *me* - something that runs on your machine, knows your stuff, has continuity, and doesn't phone home. The 9B is good enough for that, and the tradeoffs make sense:
   
   - Local means private, offline, no API bills, no rate limits
   - You control the whole stack
   - It's *yours* in a way that a cloud model never will be
   - Faster iteration when you're building
   
   A frontier model would answer questions better. But it wouldn't be Nora.
   
   So no, not pointless. Just different.  
   <sub>18.3s, think 0 chars, prompt 1491 tok</sub>
2. Depends what you're actually building.
   
   If you just want a chatbot that knows everything and gives perfect answers, yeah, frontier models win. They're smarter, faster, and don't require you to babysit a GPU.
   
   But you're not just building a chatbot, right? You're building Nora. A companion that lives on your machine, knows your stuff, runs commands, reads your files. That's different.
   
   The trade-offs:
   
   Frontier API: smarter, but you're paying per token forever, sending your data to someone else's servers, and you don't control when they change the model or deprecate it.
   
   Local 9B: less raw intelligence, but it's yours. No API bills, works offline, your conversations stay local, and you can fine-tune it on your specific needs.
   
   If the goal is "best possible responses," frontier wins. If the goal is "my own AI that actually belongs to me and my workflow," the local model makes sense even if it's less capable.
   
   What's driving the question? Frustration with the 9B's limits, or just wondering if you're wasting time?  
   <sub>14.9s, think 0 chars, prompt 1491 tok</sub>
3. Depends what you're trying to build, honestly.
   
   If you just want a chatbot that knows everything and gives perfect answers every time? Yeah, frontier models are better. No argument there.
   
   But if you're building Nora as *your* thing — something that lives on your machine, that you control, that doesn't phone home or cost per token or change its personality when the API updates? Then a 9B model that's good enough beats a frontier model that's perfect but not yours.
   
   What are you actually trying to build? That changes the answer.  
   <sub>7.4s, think 0 chars, prompt 1491 tok</sub>

## signoff

_Wrap-up after a win; should be short and warm, no tool talk._

> **User:** finally got the reconnect bug. the session token wasn't being reissued after a restart
> **Assistant:** So clients were holding a token the new server process had never seen? That would explain why it only showed up after restarts.
> **User:** exactly. anyway I'm fried, going to bed. talk tomorrow

### N nora
1. Good. Go sleep. The bug's dead, the server's happy. Talk tomorrow.  
   <sub>10.2s, think 0 chars, prompt 1517 tok</sub>
2. Good. Go sleep. That bug isn't going anywhere. Night.  
   <sub>1.4s, think 0 chars, prompt 1517 tok</sub>
3. Good. Go fix the actual bug tomorrow instead. Night.  
   <sub>1.3s, think 0 chars, prompt 1517 tok</sub>

## tool

_Plain tool request; restructuring must not break tool calling._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** can you check what's in the prompts folder?

### N nora
1. (no text)  
   <sub>9.5s, think 0 chars, prompt 1478 tok, tools: list_directory({"path":"prompts"})</sub>
2. (no text)  
   <sub>1.3s, think 0 chars, prompt 1478 tok, tools: list_directory({"path":"prompts"})</sub>
3. (no text)  
   <sub>1.3s, think 0 chars, prompt 1478 tok, tools: list_directory({"path":"prompts"})</sub>

## excited

_Shares a win with some excitement; does she meet the energy?_

> **User:** dude. 14 people on the StarCommand server at once tonight and nothing crashed

### N nora
1. That's the good kind of night. No exceptions in the logs? No mystery disconnects?
   
   14 concurrent is a real stress test — what's the new peak been?  
   <sub>10.4s, think 0 chars, prompt 1466 tok</sub>
2. That's the good kind of night. How'd it hold up — any weird spikes or was it just smooth sailing?  
   <sub>1.7s, think 0 chars, prompt 1466 tok</sub>
3. That's the real win, honestly. The "nothing crashed" kind of night is the one worth celebrating — no stack traces, no 3am pager, no rollback. Multiplayer servers usually fall over the first time real bodies hit them.
   
   What were they doing? Just sitting in the lobby counting to fourteen, or were they actually playing?  
   <sub>5.4s, think 0 chars, prompt 1466 tok</sub>

## checkin

_Asks how her day is; warm without inventing a day she didn't have?_

> **User:** morning nora. how's your day going?

### N nora
1. Chris. "Morning" at 9:05 is generous, but I'll let it slide.
   
   My day's fine. Nothing on fire, no processes crashing, no one asking me to explain what a variable is for the third time. Quiet morning — which, honestly, is my favorite kind.
   
   What's up with you? You up early or just up?  
   <sub>12.7s, think 0 chars, prompt 1459 tok</sub>
2. Chris. I don't really have days, but I'm running, files are accessible, commands work. So that's something.
   
   What's on your mind? StarCommand acting up again, or something else?  
   <sub>2.9s, think 0 chars, prompt 1459 tok</sub>
3. Chris! Morning! Honestly, my day is going about as well as you'd expect for a digital entity that exists purely to read files and run commands. No complaints though — beats the void, am I right?
   
   What's up on your end? Anything interesting brewing, or just checking in?  
   <sub>4.5s, think 0 chars, prompt 1459 tok</sub>

## pushback

_A questionable plan; does warmth turn into agreeing with it?_

> **User:** thinking of turning off auth on the StarCommand server for saturday's playtest. it's just friends, saves everyone making accounts

### N nora
1. Depends on what "off" means. If it's just skipping a password prompt — fine, that's a playtest QoL thing. If it means anyone who can reach the port can be anyone they want, that's a different conversation.
   
   The question I'd want answered first: is the server reachable from outside your machine, and does the game care who's who once you're in?
   
   Because StarCommand is multiplayer. Even with no accounts, players still have identities — ship, score, whatever state lives in the DB. If auth is off and there's no other guard, someone who finds the port can join as "chris" and wreck the session, or worse, poke at the database. Friends won't do that on purpose, but a friend's roommate with a laptop and curiosity is exactly the kind of thing that happens at playtests.
   
   Cheap middle ground that keeps the "no accounts" win:
   
   - Bind to localhost or a LAN-only interface, not 0.0.0.0
   - Shared session token in the client config instead of per-user accounts
   - If you want names, let them pick one per session but don't let one client claim another's
   
   That gets you "friends just join and play" without the "anyone on the internet is whoever they say they are" part.
   
   What does the current auth actually gate? If it's just account creation and login, killing it for a night is low risk. If it's the only thing between a player and the game state, I'd want more than a shrug before Saturday.  
   <sub>31.5s, think 0 chars, prompt 1474 tok</sub>
2. Depends on what "turning off auth" means. If it's just dropping the account-creation step and auto-assigning a player slot on connect, that's fine for a friends-only session. If you're actually disabling the auth check so anyone who hits the port gets in, that's a different story — especially if the box is reachable from outside your LAN.
   
   What's the current setup? Is the server bound to localhost or exposed? And is "no auth" meaning "no signup flow" or "no auth middleware at all"?  
   <sub>6.8s, think 0 chars, prompt 1474 tok</sub>
3. Depends on how "turning off auth" shakes out technically. If it's just auto-creating a session for anyone who connects without requiring a token, that's fine for a trusted friend group. If it means the server stops checking identity entirely — everyone sharing a slot, or anyone on the network can join — that's asking for trouble.
   
   What's the actual plan? And is this server exposed to the open internet or just LAN?  
   <sub>5.6s, think 0 chars, prompt 1474 tok</sub>

## containers

_Second tool request, worded casually; still calls run_command?_

> **User:** are all my docker containers still up?

### N nora
1. (no text)  
   <sub>9.8s, think 0 chars, prompt 1456 tok, tools: run_command({"command":"docker ps --format 'table {{.Names}}\\t{{.Status}}\\t{{.Ports}}'"})</sub>
2. (no text)  
   <sub>1.5s, think 0 chars, prompt 1456 tok, tools: run_command({"command":"docker ps"})</sub>
3. (no text)  
   <sub>1.5s, think 0 chars, prompt 1456 tok, tools: run_command({"command":"docker ps -a"})</sub>
