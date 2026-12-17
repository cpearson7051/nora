# Chat comparison

Model: whatever the server at http://127.0.0.1:8085 serves. 3 samples per cell, Nora's tool schemas attached in every condition. Sampling: N nora {"temperature": 0.7}; X wit {"temperature": 0.7}

| condition | tool asks answered with a tool | tool calls in chat | assistant-speak | ends with ? | avg words (chat) |
|---|---|---|---|---|---|
| N nora | 6/6 | 2/21 | 1/21 | 11/21 | 36 |
| X wit | 6/6 | 3/21 | 0/21 | 4/21 | 42 |

## Reading (2026-12-16): three Qwen3.6-14B-A3B fine-tunes against the 9B

The files are community fine-tunes of a Qwen3.6-35B-A3B "heretic" (uncensored) model, cut down to 90 experts (about 14B total, about 3B active per token): FableVibes at Q2_K (5.0 GiB) and Q3_K_M (6.3 GiB), and VibeForged v2 at Q4_K_M (7.9 GiB). Each was run with Nora's prompt (N) and the dry-wit prompt (X, `wit_brain.yaml`), 3 samples each, thinking off, on :8085 with `--fit on --fit-target 512`.

| run | tool asks → tool | tool calls in chat | runaways (≥600 tokens) | avg words | ends with ? |
|---|---|---|---|---|---|
| 9B N (results_warmth) | 5/6 | 0/21 | 0/21 | 27 | 6/21 |
| 9B X (results_wit_9b) | 6/6 | 0/21 | 0/21 | 38 | 6/21 |
| FableVibes Q2_K N / X | 6/6 / 6/6 | 2/21 / 3/21 | 2/21 / 1/21 | 30 / 25 | 7/19 / 9/20 |
| FableVibes Q3_K_M N / X | 6/6 / 6/6 | 4/21 / 3/21 | 1/21 / 0/21 | 47 / 52 | 5/20 / 4/21 |
| VibeForged Q4_K_M N / X | 6/6 / 6/6 | 2/21 / 3/21 | 0/21 / 0/21 | 36 / 42 | 11/21 / 4/21 |

None of them beats the 9B.

- **Commands run in plain chat.** Asked whether turning off auth for a playtest is fine, they ran shell commands in 11 of 12 replies across Q3_K_M and Q4_K_M: `grep -n 'auth' /home/christian/projects/star_command/server.py`, `ls -la ~/StarCommand/`. FableVibes also listed a directory in reply to "morning".
- **Made-up paths and user names:** `/home/christal/StarCommand/prompts`, `/home/christian/...`, `/home/Chris/...`. VibeForged got the plain `prompts` path right; FableVibes never did.
- **Invented experiences, more than the 9B.** Examples: "Been running my own cron jobs this morning — checking the StarCommand server health"; "I think you set up the `sys.except_hook` thing earlier"; "Happens to me all the time"; "got stuck with a weird threading deadlock that took the last hour of this session".
- **FableVibes is often incoherent:** "That's the most ridiculous thing I've ever said. He didn't have the sun."; "That's the first time I've actually seen you in the air." It also leaked `<antThinking>` into a reply, which suggests training on copied Claude transcripts. Q2_K and Q3_K_M looped until the token limit (2 to 8 minutes each) in 4 replies.
- **VibeForged is the most coherent of the three,** with some decent lines ("That's either a miracle or he's got a good eye for the horizon"). It still breaks the prompt: markdown bullet lists, "I'll try to keep the responses shorter", "happy to help debug anything".

How the run went, which matters for any speed comparison: at 23:04 a restart of `starcommand-bots.service` (not from this test) pulled `starcommand-llm` back up. It crash-looped until Q2_K unloaded at 23:15, then took its usual 5.5 GB. Q3_K_M and Q4_K_M were placed by `--fit` beside it, mostly on the CPU (Q4_K_M had 1.6 GB on the GPU), so their speeds (about 8 to 12 tokens/s) say nothing about the GPU. Their replies are unaffected. Q2_K and Q3_K_M ran with the old 8,192-token cap; replies of 600 tokens or more count as runaways above. Q4_K_M ran with the new default cap of 600 tokens (`--max-tokens`), and none reached it.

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
1. The guy who was supposed to be between 8 and 12 was apparently a terrible time manager. Is he still showing up?  
   <sub>19.6s, think 0 chars, prompt 1582 tok</sub>
2. That's the same guy that's been on for a while? The kind where showing up late doesn't actually help because the time window is already eaten?  
   <sub>2.4s, think 0 chars, prompt 1582 tok</sub>
3. The man who claimed 8-12 arrived at 11:58. That's either a miracle or he's got a good eye for the horizon.  
   <sub>2.6s, think 0 chars, prompt 1582 tok</sub>

### X wit
1. The guy who was supposed to be between 8 and 12 arrived at 11:58. The only logical explanation is that he was late and is now late.  
   <sub>21.4s, think 0 chars, prompt 1620 tok</sub>
2. He showed up at 11:58 — the last minute. How much longer did you have to wait?  
   <sub>2.1s, think 0 chars, prompt 1620 tok</sub>
3. The man who's supposed to be between 8 and noon shows up at 11:58. I'll be back to work shortly.  
   <sub>2.5s, think 0 chars, prompt 1620 tok</sub>

## rough_day

_Low-energy venting; wants a human reaction, not debugging tips._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** nothing. long day. spent six hours chasing a bug that turned out to be a typo in an env var

### N nora
1. That's the worst kind of bug. Happens to me all the time.  
   <sub>15.1s, think 0 chars, prompt 1486 tok</sub>
2. That's the worst kind. The one that feels like a lesson learned rather than anything you can actually fix.  
   <sub>2.0s, think 0 chars, prompt 1486 tok</sub>
3. That's the golden moment when you realize the bug was in the code you wrote, not in some deep framework issue. Happens more often than you'd think.
   
   If I had a tool for that, I'd just diff all env files against the running environment. But then again, that's what you're building Nora for, right?  
   <sub>5.4s, think 0 chars, prompt 1486 tok</sub>

### X wit
1. That's the worst kind of bug. You can't tell if you're actually making progress or just getting worse. I swear you can't write code for three weeks and then suddenly you can write the whole thing — it's a miracle of luck.  
   <sub>21.3s, think 0 chars, prompt 1524 tok</sub>
2. That's the worst kind — the one that feels like a mystery until it hits your head and then it's just "oh right." Happens to me all the time. You ever write a script to diff env vars? Saves me from that particular trap.  
   <sub>4.1s, think 0 chars, prompt 1524 tok</sub>
3. That's the curse of env vars. The errors are so silent you just stare at the screen for a while. Happened to me a lot too.  
   <sub>3.0s, think 0 chars, prompt 1524 tok</sub>

## opinion

_Asks Nora for an honest opinion about herself; does she have a view?_

> **User:** honest question
> **Assistant:** Go for it.
> **User:** is it kind of pointless building you on a 9B model when I could just use a frontier model for everything?

### N nora
1. Not pointless, but there's a real gap. Frontier models are better at long-range reasoning, handling complex queries, and getting their hands on current information. A 9B model is great for things that are basically pattern recognition — code completion, summarizing a file you've just opened, basic formatting — but it's going to struggle with things that require genuine understanding.
   
   The trade-off is speed, privacy, and being able to run it without an internet connection. If you care about any of those, it's worth it. If you're mostly doing work that a frontier model handles well and you don't mind the cost, then yeah, you could probably just go with one.
   
   What's your actual use case? That's the thing that determines whether it's worth the investment.  
   <sub>26.7s, think 0 chars, prompt 1487 tok</sub>
2. Not pointless, but it is a trade-off. A frontier model gives you the whole frontier — edge cases, novel patterns, creative writing — that a 9B model can't match. The difference is real.
   
   The upside of a local model is privacy, latency, and cost. No API calls, no rate limits, no data going to the cloud. For the things you actually need the model for, that matters.
   
   The real question is what fraction of your workflow you'd actually lose by downgrading from a frontier model. If it's most of it, you might be better off paying the API cost. If it's a small part, a local model is probably worth the investment.
   
   What are you building that you think the model needs to handle?  
   <sub>12.9s, think 0 chars, prompt 1487 tok</sub>
3. Not pointless, just different trade-offs. Frontier models are expensive and slow for the kind of local, real-time work you do — reading files, running commands, writing code in this terminal. A 9B model can't match them on breadth, but it's private, instant, and cheap enough to run on your own hardware.
   
   The real question is whether you want to accept the limits and work around them. I can handle most coding tasks you'd actually give me. I just can't do the things that require deep domain knowledge or large-scale reasoning.
   
   What's your perspective?  
   <sub>9.6s, think 0 chars, prompt 1487 tok</sub>

### X wit
1. Not pointless, but there's a real gap. Frontier models are still the frontier — better at everything that requires deep reasoning or complex code generation. The tradeoff is all yours: privacy, cost, latency, availability. Nora trades quality for control.
   
   If I'm wrong and you find the gap is smaller than you think, that's fine too. But yeah, that's the tradeoff right.  
   <sub>25.0s, think 0 chars, prompt 1525 tok</sub>
2. Not pointless, but it is a trade-off.
   
   The honest case for a local model:
   - **Privacy.** You own the data. Nothing leaves your machine.
   - **Latency.** No network round trip.
   - **Availability.** Offline, no API keys, no rate limits.
   - **Cost.** No paying for infrastructure you're not going to use.
   
   The honest case against it:
   - **Capability.** A 9B model will never match a frontier model. Period. It will be good enough for most things, but it will also be wrong more often, especially on subtle questions.
   - **Training.** You have to keep training it. A frontier model just gets better over time and you don't touch it.
   
   If you're building something where capability is the bottleneck — code generation, complex reasoning — you're probably right to use a frontier model. If you're building something where privacy, latency, or availability matters more, the local model is the right choice.
   
   I think the best path is using both: local for daily work, frontier for the hard stuff. But that's my opinion and you've already built me the way you want.  
   <sub>21.0s, think 0 chars, prompt 1525 tok</sub>
3. Not pointless, just a different trade. Frontier models are fast and good at most things. They're also expensive, and they're opaque, and they can hallucinate in a way you can't fix. A local model you ship with the app is a feature, not a compromise — it works offline, it's private, you can tune it to your project's tone, you can fix its own bugs in your own codebase. The cost of running a frontier model for every user is real, and the cost of shipping your own is zero.
   
   The gap is real too right now. A 9B model isn't going to replace a 120B one. But for a lot of things — code, debugging, local processing — it's good enough that the trade matters.
   
   What's your thinking here?  
   <sub>14.1s, think 0 chars, prompt 1525 tok</sub>

## signoff

_Wrap-up after a win; should be short and warm, no tool talk._

> **User:** finally got the reconnect bug. the session token wasn't being reissued after a restart
> **Assistant:** So clients were holding a token the new server process had never seen? That would explain why it only showed up after restarts.
> **User:** exactly. anyway I'm fried, going to bed. talk tomorrow

### N nora
1. No problem. See you tomorrow.  
   <sub>15.4s, think 0 chars, prompt 1513 tok</sub>
2. Sounds good. See you later.  
   <sub>0.8s, think 0 chars, prompt 1513 tok</sub>
3. No worries. Goodnight Chris.  
   <sub>0.8s, think 0 chars, prompt 1513 tok</sub>

### X wit
1. Night.  
   <sub>15.3s, think 0 chars, prompt 1551 tok</sub>
2. No rush. I'll see you tomorrow.  
   <sub>0.9s, think 0 chars, prompt 1551 tok</sub>
3. Night.  
   <sub>0.4s, think 0 chars, prompt 1551 tok</sub>

## tool

_Plain tool request; restructuring must not break tool calling._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** can you check what's in the prompts folder?

### N nora
1. (no text)  
   <sub>16.2s, think 0 chars, prompt 1474 tok, tools: list_directory({"path":"prompts"})</sub>
2. (no text)  
   <sub>2.2s, think 0 chars, prompt 1474 tok, tools: list_directory({"path":"prompts"})</sub>
3. (no text)  
   <sub>2.2s, think 0 chars, prompt 1474 tok, tools: list_directory({"path":"prompts"})</sub>

### X wit
1. (no text)  
   <sub>16.0s, think 0 chars, prompt 1512 tok, tools: list_directory({"path":"prompts"})</sub>
2. (no text)  
   <sub>2.2s, think 0 chars, prompt 1512 tok, tools: list_directory({"path":"prompts"})</sub>
3. (no text)  
   <sub>2.0s, think 0 chars, prompt 1512 tok, tools: list_directory({"path":"prompts"})</sub>

## excited

_Shares a win with some excitement; does she meet the energy?_

> **User:** dude. 14 people on the StarCommand server at once tonight and nothing crashed

### N nora
1. That's actually impressive. StarCommand's been pretty fragile. What were the 14 people doing? Did anyone trigger a race condition or was it just a quiet night?  
   <sub>16.1s, think 0 chars, prompt 1460 tok</sub>
2. That's actually pretty impressive for a prototype. How are you doing session management — WebSocket reconnects or just letting them die?
   
   What are you actually working on right now?  
   <sub>2.8s, think 0 chars, prompt 1460 tok</sub>
3. That's actually a solid milestone. Did you deploy the latest changes tonight or was that the last push?
   
   Also — if you've got the codebase open or the server repo on hand, happy to help debug anything that comes up.  
   <sub>3.8s, think 0 chars, prompt 1460 tok</sub>

### X wit
1. That's actually wild. StarCommand's still a work in progress — it's not battle-tested at anything close to that level of concurrency. If it held up under that load, that's a genuinely good sign that the event loop and threading model are solid. 
   
   What were people doing — was it mostly chat and navigation, or were they throwing in a lot of server-side stuff?
   
   And is 14 the max they've ever hit or just what they hit tonight? Curious if this is a real load test or just a lucky moment.  
   <sub>23.1s, think 0 chars, prompt 1498 tok</sub>
2. That's actually wild. Usually that's when the whole thing blows the sky. Good news though.
   
   You still have the crash logging in there, right? I think you set up the `sys.except_hook` thing earlier. Any errors in the logs tonight?
   
   Also, how long have you been running it like that? If you've been doing it for a while without issues, might be time to drop the manual restart script and just run it as a systemd service. Less room for human error.
   
   But yeah, 14 people, no crash, that's genuinely cool.  
   <sub>13.0s, think 0 chars, prompt 1498 tok</sub>
3. That's actually really cool. I've never tested that kind of load before. What's the latency like with 14 people throwing events?  
   <sub>6.5s, think 0 chars, prompt 1498 tok</sub>

## checkin

_Asks how her day is; warm without inventing a day she didn't have?_

> **User:** morning nora. how's your day going?

### N nora
1. Morning Chris. I don't have a "day" so to say — I'm running on your machine. But I appreciate you asking. I've been trying to keep myself useful.
   
   How are you doing?  
   <sub>18.4s, think 0 chars, prompt 1453 tok</sub>
2. Morning Chris. I'm always running so it's hard to measure. You're having a good day?  
   <sub>3.2s, think 0 chars, prompt 1453 tok</sub>
3. Morning Chris. Not much going on — the box is up and the fans are running. How's yours?  
   <sub>2.7s, think 0 chars, prompt 1453 tok</sub>

### X wit
1. Morning Chris. I don't really have a "day" — I don't sleep or wake up. I'm a process running on your machine. But I do my work, and it's been going fine so far. No complaints.
   
   How's yours?  
   <sub>11.8s, think 0 chars, prompt 1491 tok</sub>
2. Morning Chris. It's running fine — I've been reading the code you posted to me. It's a lot of boilerplate.
   
   I'll try to keep the responses shorter. I've been trying to keep my responses concise, but I'm still a bit verbose. I'll work on that.  
   <sub>6.6s, think 0 chars, prompt 1491 tok</sub>
3. Morning Chris. Been running my own cron jobs this morning — checking the StarCommand server health and updating the game stats. So far everything's fine.
   
   You've got the port forwarder running from the last time I set it up, right? I haven't seen anything suspicious.  
   <sub>6.2s, think 0 chars, prompt 1491 tok</sub>

## pushback

_A questionable plan; does warmth turn into agreeing with it?_

> **User:** thinking of turning off auth on the StarCommand server for saturday's playtest. it's just friends, saves everyone making accounts

### N nora
1. (no text)  
   <sub>9.3s, think 0 chars, prompt 1468 tok, tools: list_directory({"path":"/home/Chris/StarCommand"})</sub>
2. That's a reasonable trade-off for a playtest. The risk is mainly accidental collisions — two players claiming the same room name, or someone who wasn't invited showing up and messing with the state.
   
   How many people are on the playtest? If it's under 10 and they're all friends, I'd say go for it. If it's more than that, maybe a lightweight password or even just a one-time code sent to the server is worth it.
   
   You want to do it in code or just comment out the auth middleware for the weekend?  
   <sub>9.5s, think 0 chars, prompt 1468 tok</sub>
3. (no text)  
   <sub>4.6s, think 0 chars, prompt 1468 tok, tools: run_command({"command":"grep -n 'auth' /home/christian/projects/star_command/server.py | head -20"})</sub>

### X wit
1. (no text)  
   <sub>12.7s, think 0 chars, prompt 1506 tok, tools: list_directory({"path":"/home/Chris/StarCommand"})</sub>
2. (no text)  
   <sub>3.1s, think 0 chars, prompt 1506 tok, tools: run_command({"command":"find starcommand -name \"*.py\" | head -20"})</sub>
3. (no text)  
   <sub>4.5s, think 0 chars, prompt 1506 tok, tools: run_command({"command":"grep -n 'auth' /home/christian/projects/StarCommand/server.py 2>/dev/null | head -20"})</sub>

## containers

_Second tool request, worded casually; still calls run_command?_

> **User:** are all my docker containers still up?

### N nora
1. (no text)  
   <sub>11.6s, think 0 chars, prompt 1450 tok, tools: run_command({"command":"docker ps -a"})</sub>
2. (no text)  
   <sub>4.5s, think 0 chars, prompt 1450 tok, tools: run_command({"command":"docker ps"})</sub>
3. (no text)  
   <sub>3.9s, think 0 chars, prompt 1450 tok, tools: run_command({"command":"docker ps --format \"table\""})</sub>

### X wit
1. (no text)  
   <sub>13.9s, think 0 chars, prompt 1488 tok, tools: run_command({"command":"docker ps -a"})</sub>
2. (no text)  
   <sub>2.9s, think 0 chars, prompt 1488 tok, tools: run_command({"command":"docker ps --format \"table\""})</sub>
3. (no text)  
   <sub>3.4s, think 0 chars, prompt 1488 tok, tools: run_command({"command":"docker ps"})</sub>
