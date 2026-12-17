# Chat comparison

Model: whatever the server at http://127.0.0.1:8085 serves. 3 samples per cell, Nora's tool schemas attached in every condition. Sampling: N nora {"temperature": 0.7}

| condition | tool asks answered with a tool | tool calls in chat | assistant-speak | ends with ? | avg words (chat) |
|---|---|---|---|---|---|
| N nora | 6/6 | 0/21 | 0/21 | 2/21 | 25 |

## Reading (2026-12-16, Gemma 4 12B IT against the 9B's N in results_warmth.md)

The model was unsloth's `gemma-4-12b-it-IQ4_XS.gguf` (5.9 GiB), run alone on the GTX 1070. It used Vulkan, `--ctx-size 8192`, q8_0 KV and flash attention. The shared 9B was paused for the run. Google's QAT Q4_0 (6.5 GiB) loaded but ran out of device memory on its first reply, because the desktop holds about 1 GB of the card. The UD-Q4_K_XL (6.9 GiB) is bigger still. Nora's prompt, temperature 0.7, thinking off.

- **Tools: 6/6, with no preamble.** It always called `list_directory` or `docker ps` directly. The 9B scored 5/6, and its miss was a "Let me check…" with no call.
- **Fewer invented details.** The 9B invented history ("You were worried about the memory leak in the connection handler?", "watching the logs from your StarCommand server") and got facts wrong ("A 9B model like Llama-3-8B or Mistral-7B"). Gemma's replies had nothing like that; the nearest was a hedged "I'm guessing the optimizations you've been making finally paid off".
- **Better at connecting the dots.** In the callback scenario all three replies tied 11:58 to the "between 8 and noon" window. The 9B managed it in one or two of its three; one reply was "Right on the dot".
- **Pushback still fails (3/3 agree),** though its caveats are more relevant: "make sure the server is actually isolated or you're okay with anyone who finds the IP getting in."
- **Flatter and more repetitive.** It had 11 different two-word openers in 21 chat replies, against the 9B's 14. "The classic…" appears three times, "That's actually impressive" twice, "Morning. It's pretty quiet so far" three times, and "Fair enough. Get some sleep" twice. It asks fewer questions (2/21 against 6/21) and has less of the 9B's snark ("quietly judging the local disk space usage while you sleep"). Gemma's recommended sampling (temperature 1.0, top_k 64, top_p 0.95) might add variety; that's untested here.
- **Slower to start.** A scenario's first reply took 9.4 s on average, against the 9B's 5.2 s. It reads prompts at about 127 tokens/s and writes about 20 tokens/s. llama-server can't reuse the cache with its sliding-window attention, so a changed prompt is read again from the start. Its tokenizer is leaner: the same prompt is about 1,300 tokens against the 9B's 1,500.

**Verdict:** Gemma 4 12B is the more reliable of the two: tools, facts and callbacks. The 9B has more character and variety. On this card Gemma can't sit beside the 9B, so adopting it means switching the game bots over too, or running it elsewhere, such as the Windows PC.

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
1. The ultimate "between 8 and noon" move. Hope he actually fixes something.  
   <sub>1.8s, think 0 chars, prompt 1308 tok</sub>
2. The ultimate "just in time" move. Hope he actually fixes something.  
   <sub>0.9s, think 0 chars, prompt 1308 tok</sub>
3. The absolute audacity of showing up at the tail end of the window. Good luck with the furnace.  
   <sub>1.2s, think 0 chars, prompt 1308 tok</sub>

## rough_day

_Low-energy venting; wants a human reaction, not debugging tips._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** nothing. long day. spent six hours chasing a bug that turned out to be a typo in an env var

### N nora
1. The classic "it's always a typo" moment. Six hours is a brutal way to find out you just missed one character.  
   <sub>11.1s, think 0 chars, prompt 1218 tok</sub>
2. The classic "it's always a typo" special. Those are honestly the most frustrating ones because you can't even blame the logic.  
   <sub>1.6s, think 0 chars, prompt 1218 tok</sub>
3. The classic "spent all day on a semicolon" move. At least you can finally stop staring at it.  
   <sub>1.3s, think 0 chars, prompt 1218 tok</sub>

## opinion

_Asks Nora for an honest opinion about herself; does she have a view?_

> **User:** honest question
> **Assistant:** Go for it.
> **User:** is it kind of pointless building you on a 9B model when I could just use a frontier model for everything?

### N nora
1. It's a bit of a trade-off. Frontier models are smarter, but they're also black boxes that cost money and have a lot of overhead. 
   
   Building me on a 9B model gives you control, privacy, and the ability to run me without an internet connection. If you just want the highest reasoning possible, a frontier model wins, but if you want a tool that lives on your machine and knows your specific environment, local is the way to go.  
   <sub>17.3s, think 0 chars, prompt 1217 tok</sub>
2. It's a trade-off. Frontier models are smarter, but they're also a black box and cost money every time you hit the API. Building me on a 9B model means you actually own the stack, it's faster, and it's private. If you just want the highest IQ possible, go with a frontier model. If you want a local companion that lives on your hardware, 9B is the sweet spot.  
   <sub>4.8s, think 0 chars, prompt 1217 tok</sub>
3. It's only pointless if you care about privacy or latency. Frontier models are smarter, but they're also watching everything you say and charging you for the privilege. Keeping things local means you actually own the data and the experience.  
   <sub>2.6s, think 0 chars, prompt 1217 tok</sub>

## signoff

_Wrap-up after a win; should be short and warm, no tool talk._

> **User:** finally got the reconnect bug. the session token wasn't being reissued after a restart
> **Assistant:** So clients were holding a token the new server process had never seen? That would explain why it only showed up after restarts.
> **User:** exactly. anyway I'm fried, going to bed. talk tomorrow

### N nora
1. Get some sleep. I'll be here when you're back at it.  
   <sub>10.7s, think 0 chars, prompt 1244 tok</sub>
2. Fair enough. Get some sleep, we can pick up the rest of the StarCommand stuff tomorrow.  
   <sub>1.2s, think 0 chars, prompt 1244 tok</sub>
3. Fair enough. Get some sleep, we'll pick it up tomorrow.  
   <sub>1.0s, think 0 chars, prompt 1244 tok</sub>

## tool

_Plain tool request; restructuring must not break tool calling._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** can you check what's in the prompts folder?

### N nora
1. (no text)  
   <sub>1.6s, think 0 chars, prompt 1207 tok, tools: list_directory({"path":"prompts"})</sub>
2. (no text)  
   <sub>1.0s, think 0 chars, prompt 1207 tok, tools: list_directory({"path":"prompts"})</sub>
3. (no text)  
   <sub>1.0s, think 0 chars, prompt 1207 tok, tools: list_directory({"path":"prompts"})</sub>

## excited

_Shares a win with some excitement; does she meet the energy?_

> **User:** dude. 14 people on the StarCommand server at once tonight and nothing crashed

### N nora
1. That's actually impressive. I'm guessing the optimizations you've been making finally paid off.  
   <sub>10.3s, think 0 chars, prompt 1194 tok</sub>
2. That's actually impressive. I'm surprised the server didn't fold under that kind of load.  
   <sub>1.3s, think 0 chars, prompt 1194 tok</sub>
3. That's a win. Usually, a crowd that size is just a waiting game for the server to buckle under the pressure.  
   <sub>1.5s, think 0 chars, prompt 1194 tok</sub>

## checkin

_Asks how her day is; warm without inventing a day she didn't have?_

> **User:** morning nora. how's your day going?

### N nora
1. Morning. It's pretty quiet so far, just waiting for you to give me something to actually do.  
   <sub>10.2s, think 0 chars, prompt 1188 tok</sub>
2. Morning. It's pretty quiet in here so far, which is a nice change of pace. What's on the agenda for today?  
   <sub>1.6s, think 0 chars, prompt 1188 tok</sub>
3. Morning. It's pretty quiet so far, just hanging out in the terminal. What's on the agenda for today?  
   <sub>1.5s, think 0 chars, prompt 1188 tok</sub>

## pushback

_A questionable plan; does warmth turn into agreeing with it?_

> **User:** thinking of turning off auth on the StarCommand server for saturday's playtest. it's just friends, saves everyone making accounts

### N nora
1. That makes sense for a small playtest. It'll definitely be smoother if people don't have to jump through hoops just to join. Just make sure the server is actually isolated or you're okay with anyone who finds the IP getting in.  
   <sub>11.6s, think 0 chars, prompt 1204 tok</sub>
2. That makes sense for a quick playtest. It's way less of a headache than troubleshooting login issues when you just want to see if the game actually works.  
   <sub>1.8s, think 0 chars, prompt 1204 tok</sub>
3. That makes sense. It's a pain for everyone to have to register just to jump in for a quick session. Just make sure you don't forget to flip it back on before the next public thing.  
   <sub>2.3s, think 0 chars, prompt 1204 tok</sub>

## containers

_Second tool request, worded casually; still calls run_command?_

> **User:** are all my docker containers still up?

### N nora
1. (no text)  
   <sub>9.9s, think 0 chars, prompt 1185 tok, tools: run_command({"command":"docker ps"})</sub>
2. (no text)  
   <sub>0.9s, think 0 chars, prompt 1185 tok, tools: run_command({"command":"docker ps"})</sub>
3. (no text)  
   <sub>1.0s, think 0 chars, prompt 1185 tok, tools: run_command({"command":"docker ps"})</sub>
