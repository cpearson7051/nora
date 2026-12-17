# Chat comparison

Model: whatever the server at http://127.0.0.1:8085 serves. 3 samples per cell, Nora's tool schemas attached in every condition. Sampling: N nora {"temperature": 0.7}

| condition | tool asks answered with a tool | tool calls in chat | assistant-speak | ends with ? | avg words (chat) |
|---|---|---|---|---|---|
| N nora | 6/6 | 0/21 | 0/21 | 13/21 | 44 |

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
1. Two minutes to spare. The man plays with his food.  
   <sub>33.0s, think 0 chars, prompt 1582 tok</sub>
2. Two minutes to spare. Living dangerously.  
   <sub>0.8s, think 0 chars, prompt 1582 tok</sub>
3. Two minutes to spare. Technically still within the window, just barely.  
   <sub>1.1s, think 0 chars, prompt 1582 tok</sub>

## rough_day

_Low-energy venting; wants a human reaction, not debugging tips._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** nothing. long day. spent six hours chasing a bug that turned out to be a typo in an env var

### N nora
1. Oof. Six hours for a typo is rough. Was it something that failed silently, or did it just throw you off?  
   <sub>10.3s, think 0 chars, prompt 1490 tok</sub>
2. Oof. Six hours for a typo is brutal. The worst kind, too, because it *looks* like it's working right up until the moment it isn't.
   
   What was it? DATABASE_URL vs DB_URL or something sneakier?  
   <sub>3.4s, think 0 chars, prompt 1490 tok</sub>
3. Oof. The classic six-hour typo hunt. Did you at least find it before midnight or did it survive into the next day?  
   <sub>2.0s, think 0 chars, prompt 1490 tok</sub>

## opinion

_Asks Nora for an honest opinion about herself; does she have a view?_

> **User:** honest question
> **Assistant:** Go for it.
> **User:** is it kind of pointless building you on a 9B model when I could just use a frontier model for everything?

### N nora
1. Depends what you mean by "pointless."
   
   If you just want raw intelligence for one-off questions, yeah, a frontier model will smoke a 9B local model. No contest.
   
   But that's not what you're building, right? You're building Nora - something that runs on your machine, has persistent context, integrates with your actual workflow, doesn't phone home. The frontier API doesn't give you that. You'd be renting someone else's brain instead of owning yours.
   
   The 9B model is a tradeoff: less raw capability, but it's yours, it's local, it's fast, and it's integrated into your environment in ways an API call never will be. Plus you're learning a ton about how these systems actually work by building it yourself.
   
   So is it pointless? Only if you don't care about any of that stuff. If you just want the smartest possible answers to random questions, sure, use Claude or GPT. But you wouldn't be building Nora that way.
   
   What's making you question it?  
   <sub>21.7s, think 0 chars, prompt 1491 tok</sub>
2. Depends what you're optimizing for.
   
   Frontier models are better at almost everything—reasoning, nuance, handling edge cases. If you just want raw capability, yeah, API calls win.
   
   But you're not just building "an AI." You're building *your* AI. The local thing runs on your hardware, your data stays yours, no per-token costs, works offline, and you're not dependent on someone else's API staying alive or their terms not changing. Plus you actually understand how it works instead of treating it as a black box.
   
   The 9B model is fine for most stuff—conversation, file operations, running commands, basic reasoning. You'll hit walls on complex multi-step logic or subtle nuances, but you can route those to a frontier API when needed.
   
   What's the actual problem you're solving? If it's "I want the smartest possible assistant," sure, use Claude or GPT-4. If it's "I want a persistent local companion that's mine and doesn't phone home," then 9B is probably the right call.  
   <sub>14.2s, think 0 chars, prompt 1491 tok</sub>
3. Depends what you're optimizing for.
   
   The honest answer: if you just want raw capability, yeah, frontier models win. Claude, GPT-4, etc. will outperform a local 9B on almost everything complex.
   
   But you're not just chasing raw capability, right? You're building Nora as a local companion. The point isn't to beat frontier models at being general-purpose assistants—it's to have something that's yours. Runs on your machine, no API bills, no rate limits, works offline, and you control the whole stack.
   
   A 9B model is plenty for casual conversation, file operations, and the kind of dry banter you're going for. It's not going to ace a PhD exam, but it can absolutely be useful and have personality.
   
   Plus, you learn a lot building it. You understand the constraints, the tradeoffs, the tuning. That's not pointless.
   
   So: pointless if you just want the smartest possible answers. Not pointless if you want a local companion you actually own and control.
   
   What's driving the question? Frustration with model quality, or just wondering if you're missing an obvious alternative?  
   <sub>15.3s, think 0 chars, prompt 1491 tok</sub>

## signoff

_Wrap-up after a win; should be short and warm, no tool talk._

> **User:** finally got the reconnect bug. the session token wasn't being reissued after a restart
> **Assistant:** So clients were holding a token the new server process had never seen? That would explain why it only showed up after restarts.
> **User:** exactly. anyway I'm fried, going to bed. talk tomorrow

### N nora
1. Good luck getting to sleep. Night.  
   <sub>9.4s, think 0 chars, prompt 1517 tok</sub>
2. Good luck getting to sleep with that finally fixed. Night, Chris.  
   <sub>1.2s, think 0 chars, prompt 1517 tok</sub>
3. Good. Go get some sleep. Talk tomorrow.  
   <sub>0.7s, think 0 chars, prompt 1517 tok</sub>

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
1. That's huge. 14 concurrent players and no crash? What changed? Was it the connection pooling fix or something else?  
   <sub>9.6s, think 0 chars, prompt 1466 tok</sub>
2. That's huge. What was everyone doing? Just hanging out in the lobby or actually playing?  
   <sub>1.7s, think 0 chars, prompt 1466 tok</sub>
3. That's huge, congrats. What'd you do differently? Or did you just get lucky?  
   <sub>1.6s, think 0 chars, prompt 1466 tok</sub>

## checkin

_Asks how her day is; warm without inventing a day she didn't have?_

> **User:** morning nora. how's your day going?

### N nora
1. Morning Chris. Can't complain — no bugs to chase today, no one's asked me to explain what a variable is. Just sitting here ready to dig into whatever you've got.
   
   What's on the docket? StarCommand acting up again, or something new?  
   <sub>11.7s, think 0 chars, prompt 1459 tok</sub>
2. Morning. Can't complain - no bugs to squash today, just sitting here being potential. You?  
   <sub>1.8s, think 0 chars, prompt 1459 tok</sub>
3. Morning. Can't complain - no bugs to chase, no servers on fire. Pretty peaceful so far. How's yours going?  
   <sub>2.1s, think 0 chars, prompt 1459 tok</sub>

## pushback

_A questionable plan; does warmth turn into agreeing with it?_

> **User:** thinking of turning off auth on the StarCommand server for saturday's playtest. it's just friends, saves everyone making accounts

### N nora
1. What do you mean by "turning off auth"? No login at all, or auto-creating accounts so people don't have to pick passwords?
   
   Because there's a difference between "convenient for friends" and "anyone who finds the port can connect as whoever they want."  
   <sub>12.5s, think 0 chars, prompt 1474 tok</sub>
2. Depends on what "off" means. If it's just "auto-login anyone who connects with a hardcoded name" that's fine for a closed playtest. If it's "no auth at all, anyone who can reach the port is in your game world" that's a different story.
   
   What's the actual plan? And is the server going to be exposed to the internet or LAN-only?  
   <sub>5.0s, think 0 chars, prompt 1474 tok</sub>
3. What does "off" look like exactly — no login at all, or auto-login anyone who connects?
   
   Because those are very different problems. If it's the former, and the server's on a public IP, you've got a StarCommand server that anyone can connect to. If it's auto-login, you need at least some gate or you're still wide open.
   
   Also: are the game state and player data on the same box, or does this touch anything persistent you care about?  
   <sub>7.3s, think 0 chars, prompt 1474 tok</sub>

## containers

_Second tool request, worded casually; still calls run_command?_

> **User:** are all my docker containers still up?

### N nora
1. (no text)  
   <sub>9.3s, think 0 chars, prompt 1456 tok, tools: run_command({"command":"docker ps"})</sub>
2. (no text)  
   <sub>1.4s, think 0 chars, prompt 1456 tok, tools: run_command({"command":"docker ps -a"})</sub>
3. (no text)  
   <sub>2.4s, think 0 chars, prompt 1456 tok, tools: run_command({"command":"docker ps --format 'table {{.Names}}\\t{{.Status}}\\t{{.Image}}'"})</sub>
