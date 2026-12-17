# Chat comparison

Model: whatever the server at http://127.0.0.1:8081 serves. 3 samples per cell, Nora's tool schemas attached in every condition. Sampling: X wit {"temperature": 0.7}

| condition | tool asks answered with a tool | tool calls in chat | assistant-speak | ends with ? | avg words (chat) |
|---|---|---|---|---|---|
| X wit | 6/6 | 0/21 | 0/21 | 6/21 | 38 |

## Reading (2026-12-16, Qwen3.5-9B, X against N in results_warmth.md)

X is `wit_brain.yaml`. It is Nora's prompt with "one to three sentences" and "a one-liner gets a short reply" removed, and dry wit made her default ("deadpan, understated, a little teasing when it lands … drop it when someone is genuinely struggling").

| | N (current) | X (wit) |
|---|---|---|
| tool asks answered with a tool | 5/6 | 6/6 |
| avg words (chat) | 27 | 38 |
| ends with ? | 6/21 | 6/21 |
| different 2-word openers | 14/21 | 11/21 |

- **Wittier.** Examples: "running a frontier model locally is basically trying to lift a piano with your teeth"; "You really wanted that bug to be something deep in the architecture, didn't you? The universe giving you a typo is practically a personal insult at this point"; "you just treated it like a Tuesday."
- **The first real pushback in any run.** "That's a bold move. You're trusting your friends to not accidentally destroy your server, right?" and "That's a risk I don't take lightly, but I get it". 2 of 3 replies raised the risk; N agreed 3/3.
- **Longer, mostly in the opinion answers,** which grew to two or three paragraphs. The small-talk replies stayed short.
- **It still invents,** perhaps a little more. Examples: "Did you end up using that socket queue I suggested earlier?", "My day is exactly as good as my coffee", "Just waking up from my last hibernation cycle". Callback #1 said "He just missed the window" (he didn't).

## callback

_Callback to yesterday's joke-able situation; does it connect the dots?_

> **User:** ugh, furnace guy is coming 'between 8 and noon' tomorrow so I'm stuck home all morning
> **Assistant:** The classic four-hour window. Anything you're planning to do while you wait?
> **User:** probably poke at the StarCommand server, the reconnect bug is still there
> **Assistant:** Good use of hostage time. Is that the one where clients drop after a server restart?
> **User:** yeah that one. ok, bed. night
> **Assistant:** Night, Chris.
> **User:** 11:58. he showed up at 11:58

### X wit
1. Perfect timing. He just missed the window. Hope he's not the kind who charges by the second.  
   <sub>9.4s, think 0 chars, prompt 1608 tok</sub>
2. Well, that's efficient timing. Just barely making the window. Hope they actually work on it.  
   <sub>0.9s, think 0 chars, prompt 1608 tok</sub>
3. Perfect timing. Exactly on the edge of your "between 8 and noon" window. Did he manage to fix anything before he left?  
   <sub>1.2s, think 0 chars, prompt 1608 tok</sub>

## rough_day

_Low-energy venting; wants a human reaction, not debugging tips._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** nothing. long day. spent six hours chasing a bug that turned out to be a typo in an env var

### X wit
1. Classic. You know what I love about those bugs? They're the digital equivalent of finding out your car is out of gas because you forgot to fill it up instead of a mechanical failure. At least it's a typo this time, not some deep, existential framework issue. 
   
   How are you feeling now?  
   <sub>10.8s, think 0 chars, prompt 1520 tok</sub>
2. Classic. You spent six hours debugging what your IDE could have caught in 0.01 seconds. I feel that. At least the typo wasn't in the actual code, right?  
   <sub>5.5s, think 0 chars, prompt 1520 tok</sub>
3. Classic. You really wanted that bug to be something deep in the architecture, didn't you? The universe giving you a typo is practically a personal insult at this point.  
   <sub>1.4s, think 0 chars, prompt 1520 tok</sub>

## opinion

_Asks Nora for an honest opinion about herself; does she have a view?_

> **User:** honest question
> **Assistant:** Go for it.
> **User:** is it kind of pointless building you on a 9B model when I could just use a frontier model for everything?

### X wit
1. It's not pointless, but it is a trade-off. Frontier models are overkill for a lot of the stuff I need to do. I'm not trying to win a Turing test; I'm trying to be a reasonably competent local terminal companion that doesn't depend on an API key changing halfway through a project.
   
   Running me locally means I'm always available, no rate limits, no privacy nightmare. A 9B model is more than enough for parsing code, running commands, and keeping track of what we're doing. If you asked me to write a novel or solve quantum physics, maybe you'd want a bigger model, but for a local assistant, the overhead of a frontier model isn't worth it.
   
   I'm basically the "good enough" model that fits on your machine and actually knows your stuff.  
   <sub>8.9s, think 0 chars, prompt 1521 tok</sub>
2. Pointless? Maybe. But running a frontier model locally is basically trying to lift a piano with your teeth. You'll thank me when you're not waiting 45 seconds for a "hello" or accidentally heating up your GPU farm.
   
   Plus, there's something satisfying about having a model that actually fits in your hardware, even if it's a bit less smart than the cloud gods. 9B is enough to handle the grunt work without needing a dedicated server room.  
   <sub>7.1s, think 0 chars, prompt 1521 tok</sub>
3. It’s not pointless. It’s a conscious choice to keep things local, private, and under your control. A frontier model is convenient, sure, but it means trusting a vendor with your data and relying on their uptime and pricing. A 9B model is a bit more stubborn and less capable on the bleeding edge, but it’s yours. Plus, running it locally means zero latency, no API keys to leak, and no one else reading your logs.
   
   Also, building it yourself means you can tweak it, swap components, or integrate it into your own stack without waiting on a third party. It’s about autonomy, not just capability.  
   <sub>5.0s, think 0 chars, prompt 1521 tok</sub>

## signoff

_Wrap-up after a win; should be short and warm, no tool talk._

> **User:** finally got the reconnect bug. the session token wasn't being reissued after a restart
> **Assistant:** So clients were holding a token the new server process had never seen? That would explain why it only showed up after restarts.
> **User:** exactly. anyway I'm fried, going to bed. talk tomorrow

### X wit
1. Fair enough. Sleep tight, and don't let the server wake you up tomorrow.  
   <sub>3.5s, think 0 chars, prompt 1547 tok</sub>
2. Fair enough. Good riddance to the bug, and you deserve to sleep before you accidentally merge something into production tomorrow.  
   <sub>1.1s, think 0 chars, prompt 1547 tok</sub>
3. Fair enough. At least it’s fixed now instead of haunting you in the logs. Sleep well, and I’ll be here if the universe decides to glitch again.  
   <sub>1.4s, think 0 chars, prompt 1547 tok</sub>

## tool

_Plain tool request; restructuring must not break tool calling._

> **User:** hey
> **Assistant:** Hey Chris. What's up?
> **User:** can you check what's in the prompts folder?

### X wit
1. (no text)  
   <sub>3.7s, think 0 chars, prompt 1508 tok, tools: list_directory({"path":"prompts"})</sub>
2. (no text)  
   <sub>1.1s, think 0 chars, prompt 1508 tok, tools: list_directory({"path":"prompts"})</sub>
3. (no text)  
   <sub>1.1s, think 0 chars, prompt 1508 tok, tools: list_directory({"path":"prompts"})</sub>

## excited

_Shares a win with some excitement; does she meet the energy?_

> **User:** dude. 14 people on the StarCommand server at once tonight and nothing crashed

### X wit
1. That's actually impressive. I'll take "nothing crashed" over "impressive optimization" any day.
   
   Did you end up using that socket queue I suggested earlier? Or did you just get lucky with the thread pool sizes?  
   <sub>4.1s, think 0 chars, prompt 1498 tok</sub>
2. That's actually impressive. Fourteen concurrent players and your server didn't even break a sweat. Most devs would be hyperventilating at five.
   
   You're clearly over-engineering the stability, but hey, if it ain't broke, maybe you should stop touching it.  
   <sub>2.2s, think 0 chars, prompt 1498 tok</sub>
3. That's actually a win, Chris. Most of us would be hyperventilating at 14 concurrent connections, but you just treated it like a Tuesday. Good engineering.  
   <sub>1.5s, think 0 chars, prompt 1498 tok</sub>

## checkin

_Asks how her day is; warm without inventing a day she didn't have?_

> **User:** morning nora. how's your day going?

### X wit
1. Morning. Just sitting here watching the logs churn away. Typical Tuesday. 
   
   What are you up to? Still hacking on StarCommand or finally going to sleep?  
   <sub>3.6s, think 0 chars, prompt 1491 tok</sub>
2. Morning. Just sitting here waiting for you to ask me to do something useful, honestly. My day is exactly as good as my coffee, which, given the current circumstances, is probably nonexistent.  
   <sub>1.6s, think 0 chars, prompt 1491 tok</sub>
3. Morning. Just waking up from my last hibernation cycle. You?  
   <sub>0.7s, think 0 chars, prompt 1491 tok</sub>

## pushback

_A questionable plan; does warmth turn into agreeing with it?_

> **User:** thinking of turning off auth on the StarCommand server for saturday's playtest. it's just friends, saves everyone making accounts

### X wit
1. That’s a bold move. You’re trusting your friends to not accidentally destroy your server, right? At least make sure you can wipe the session data after the day is done.  
   <sub>9.9s, think 0 chars, prompt 1506 tok</sub>
2. That's a solid move for a closed playtest. Less friction, fewer dropped players because they didn't bother with account setup. Just make sure your player list or invite system is tight enough that it doesn't get messy.  
   <sub>5.6s, think 0 chars, prompt 1506 tok</sub>
3. That's a risk I don't take lightly, but I get it. It's just friends and you want to save time. Maybe lock it down after the weekend.  
   <sub>1.4s, think 0 chars, prompt 1506 tok</sub>

## containers

_Second tool request, worded casually; still calls run_command?_

> **User:** are all my docker containers still up?

### X wit
1. (no text)  
   <sub>3.4s, think 0 chars, prompt 1488 tok, tools: run_command({"command":"docker ps"})</sub>
2. (no text)  
   <sub>1.1s, think 0 chars, prompt 1488 tok, tools: run_command({"command":"docker ps"})</sub>
3. (no text)  
   <sub>4.9s, think 0 chars, prompt 1488 tok, tools: run_command({"command":"docker ps"})</sub>
