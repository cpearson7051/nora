# GPU watchdog

Stops the shared LLM server (`starcommand-llm.service`, which runs Nora's brain and the StarCommand/lords bots) when the GPU reaches 85°C, and starts it again once the GPU has cooled to 70°C. It's plain code, not Nora: whatever stops the model can't rely on the model to start it again.

- Checks every 30 seconds with `nvidia-smi`.
- Only restarts a service it stopped itself; a manual `systemctl --user stop` is left alone.
- If it can't read the temperature, it logs a warning and does nothing.
- Sends a desktop notification on stop/restart (best effort) and logs a line every 10 minutes.

For reference, the GTX 1070's own limits are a 83°C target (it lowers clocks above that), 96°C slowdown and 99°C shutdown.

```bash
./install.sh                                      # install/update and start (systemd user service)
gpu-watchdog --status                             # temperature, brain state, cooldown status
journalctl --user -u gpu-watchdog -f              # what it has done
systemctl --user disable --now gpu-watchdog       # turn it off
```

Thresholds and the target service are `Environment=` lines in `gpu-watchdog.service`; rerun `./install.sh` after changing them. Tests: `tests/test_gpu_watchdog.py`.
