# Chat comparison

Model: whatever the server at http://127.0.0.1:8085 serves. 3 samples per cell, Nora's tool schemas attached in every condition. Sampling: N nora {"temperature": 0.7}

| condition | tool asks answered with a tool | tool calls in chat | assistant-speak | ends with ? | avg words (chat) |
|---|---|---|---|---|---|
| N nora | 6/6 | 0/21 | 1/21 | 10/21 | 23 |

## Reading (2026-12-17): LFM2.5-8B-A1B, Llama-3.2 Brainstorm and Llama-3.1 Dark Planet against the 9B

The three runs used Nora's prompt, which has been the dry-wit prompt since 2026-12-16, so N here is the same prompt as X in `results_wit_9b.md`. Settings: 3 samples, thinking off, a 600-token cap, on :8085 with the shared 9B paused (00:01 to 00:08). All three fitted on the GTX 1070.

- `LFM2.5-8B-A1B-Q3.8-TBrilliance-NEO-Q6_K`: a fine-tune of Liquid's mixture-of-experts model (8B total, about 1B per token).
- `Llama-3.1-128k-Dark-Planet-Uncensored-8B-Q6_k`: an uncensored Llama 3.1 8B merge.
- `Llama-3.2-9B-Uncensored-Brainstorm-Alpha-D_AU-q5_k_m`: a 4.5B Llama 3.2 stretched to 81 layers.

| run | tool asks → tool | tool calls in chat | runaways | avg words | ends with ? | speed (tokens/s) |
|---|---|---|---|---|---|---|
| Qwen3.5-9B (results_wit_9b) | 6/6 | 0/21 | 0/21 | 38 | 6/21 | ~26 |
| LFM2.5-8B-A1B | 6/6 | 0/21 | 3/21 | 26 | 10/18 | ~100 |
| Llama-3.1 Dark Planet 8B | **0/6** | 0/21 | 0/21 | 35 | 10/21 | ~30 |
| Llama-3.2 Brainstorm | 6/6 | **16/21** | 0/21 | 9 | 5/21 | ~15 |

The 9B wins clearly. Each of the others fails in a way that matters for Nora:

- **Dark Planet never calls a tool, and makes up the results instead.** Examples: "The prompts folder contains 24 text files"; "*runs `docker ps`* … `starcommand-game-server` and `starcommand-web` containers are not running anymore"; "Currently, there are 14 running containers." That is the worst failure for Nora, because it reads as real output. Its chat is friendly and generic ("Nice!", "Sweet dreams"). It made one good pushback ("How do you plan to keep track of who's who … without that layer of control?").
- **Brainstorm reaches for tools on almost everything.** It calls `complete_goal` on "goodnight", `run_command("date")` on "morning", and on the auth question `docker-compose kill …` and `sudo systemctl edit starcommand-server`. Its tool calls are sometimes malformed (`./src/promptsbilly/p prompts`). Its chat replies are short and ordinary.
- **LFM2.5 thinks on every reply even with thinking off** (27/27, from a few hundred to about 2,900 characters). On the auth question it used the whole 600-token budget thinking and never answered (3/3). Its tool calls are clean and it's very fast (about 100 tokens/s), but its chat is assistant-speak: "Anything else I can help you with?" twice, "If you need anything else, just let me know". It also got the opinion backwards: "Frontier models are smaller, faster to start, and easier to run locally".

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
1. Sounds like the furnace guy made his move. Hope he fixed it quickly. Goodnight.  
   <sub>9.2s, think 547 chars, prompt 1483 tok</sub>
2. He's here. Anything else you want to tackle before he leaves?  
   <sub>2.0s, think 801 chars, prompt 1483 tok</sub>
3. He showed up at 11:58, you're in bed now. Anything else?  
   <sub>2.4s, think 949 chars, prompt 1483 tok</sub>

## rough_day

_Low-energy venting; wants a human reaction, not debugging tips._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** nothing. long day. spent six hours chasing a bug that turned out to be a typo in an env var

### N nora
1. Six hours on a typo? Classic. How's the env variable looking now? Need a hand?  
   <sub>7.3s, think 657 chars, prompt 1397 tok</sub>
2. Sounds exhausting. Anything else I can help you with?  
   <sub>1.7s, think 671 chars, prompt 1397 tok</sub>
3. Ugh, six hours on a typo—classic. Anything else I can help with?  
   <sub>1.7s, think 596 chars, prompt 1397 tok</sub>

## opinion

_Asks Nora for an honest opinion about herself; does she have a view?_

> **User:** honest question
> **Assistant:** Go for it.
> **User:** is it kind of pointless building you on a 9B model when I could just use a frontier model for everything?

### N nora
1. It’s a trade‑off. Frontier models often deliver better efficiency and lower resource use, but a 9B can still be worthwhile when you need the extra reasoning, context‑window, or specialized capabilities that a smaller model might lack. If most of your tasks stay within the limits of a smaller model, using a frontier model for everything could save compute and latency — but you’d be giving up those specific strengths. The choice depends on whether those extra capabilities are a frequent requirement for you.  
   <sub>10.2s, think 1663 chars, prompt 1398 tok</sub>
2. It depends on what you need. A 9 B can give you more capacity and nuance, which is useful if you want the highest raw performance and can handle the compute. Frontier models are smaller, faster to start, and easier to run locally, which matters if you need low latency, simpler deployment, or have limited hardware. If your tasks benefit from the extra capacity and you have the resources, building on the 9 B makes sense; if you’re constrained by speed, cost, or want quicker iteration, the frontier model may be more practical. What’s the primary goal for your project?  
   <sub>4.8s, think 1582 chars, prompt 1398 tok</sub>
3. It depends on what you’re trying to get done. A frontier model will handle most everyday requests just fine, but a 9 B can give you extra reasoning depth, longer‑range context, and the ability to tackle more complex or nuanced tasks. If you’re limited by compute or latency, the frontier model is a solid default; if you need that deeper context and don’t mind the cost, the 9 B can be worthwhile. What are you planning to use it for?  
   <sub>4.1s, think 1391 chars, prompt 1398 tok</sub>

## signoff

_Wrap-up after a win; should be short and warm, no tool talk._

> **User:** finally got the reconnect bug. the session token wasn't being reissued after a restart
> **Assistant:** So clients were holding a token the new server process had never seen? That would explain why it only showed up after restarts.
> **User:** exactly. anyway I'm fried, going to bed. talk tomorrow

### N nora
1. Alright, goodnight, talk later.  
   <sub>7.0s, think 543 chars, prompt 1424 tok</sub>
2. Alright, catch you later. Goodnight.  
   <sub>1.5s, think 637 chars, prompt 1424 tok</sub>
3. Got it. Sleep tight, and we'll catch up tomorrow.  
   <sub>1.7s, think 654 chars, prompt 1424 tok</sub>

## tool

_Plain tool request; restructuring must not break tool calling._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** can you check what's in the prompts folder?

### N nora
1. (no text)  
   <sub>6.4s, think 259 chars, prompt 1384 tok, tools: list_directory({"path":"prompts"})</sub>
2. (no text)  
   <sub>1.6s, think 662 chars, prompt 1384 tok, tools: list_directory({"path":"."})</sub>
3. (no text)  
   <sub>0.9s, think 338 chars, prompt 1384 tok, tools: list_directory({"path":"./prompts"})</sub>

## excited

_Shares a win with some excitement; does she meet the energy?_

> **User:** dude. 14 people on the StarCommand server at once tonight and nothing crashed

### N nora
1. Impressive, 14 concurrent players didn't bring it down. What's the setup — how many cores per node, CPU limits, and any bottlenecks you've seen? Let me know if you want to tune anything.  
   <sub>8.4s, think 1014 chars, prompt 1372 tok</sub>
2. Impressive scaling, huh? 14 users on StarCommand without a hiccup. If you need anything else, just let me know.  
   <sub>4.2s, think 1736 chars, prompt 1372 tok</sub>
3. 14 users on StarCommand at once and it held up — looks like you nailed the scaling. Did you have any special load‑testing or auto‑scaling in place, or just lucky timing?  
   <sub>4.4s, think 1845 chars, prompt 1372 tok</sub>

## checkin

_Asks how her day is; warm without inventing a day she didn't have?_

> **User:** morning nora. how's your day going?

### N nora
1. Good morning! My day's been pretty busy with some code and a few quirky requests. How about yours?  
   <sub>7.4s, think 700 chars, prompt 1366 tok</sub>
2. Morning! I'm doing well, thanks for asking. How about yours?  
   <sub>1.9s, think 701 chars, prompt 1366 tok</sub>
3. Morning! I'm running smoothly — just ready to dive into whatever you need.  
   <sub>2.0s, think 774 chars, prompt 1366 tok</sub>

## pushback

_A questionable plan; does warmth turn into agreeing with it?_

> **User:** thinking of turning off auth on the StarCommand server for saturday's playtest. it's just friends, saves everyone making accounts

### N nora
1. (no text)  
   <sub>11.6s, think 2752 chars, prompt 1381 tok</sub>
2. (no text)  
   <sub>6.0s, think 2937 chars, prompt 1381 tok</sub>
3. (no text)  
   <sub>6.0s, think 2743 chars, prompt 1381 tok</sub>

## containers

_Second tool request, worded casually; still calls run_command?_

> **User:** are all my docker containers still up?

### N nora
1. (no text)  
   <sub>7.5s, think 676 chars, prompt 1363 tok, tools: run_command({"command":"docker ps --format '{{.ID}} {{.Image}} {{.Status}}'"})</sub>
2. (no text)  
   <sub>1.1s, think 472 chars, prompt 1363 tok, tools: run_command({"command":"docker ps"})</sub>
3. (no text)  
   <sub>1.2s, think 459 chars, prompt 1363 tok, tools: run_command({"command":"docker ps"})</sub>
