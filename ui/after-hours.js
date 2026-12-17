// After Hours. A shallow portrait mesh with a weighted neck, breathing motion,
// and a ponytail following the head. All artwork coordinates are in source pixels.
(function () {
  "use strict";

  const vertex = `#version 300 es
    uniform bool room;
    uniform vec4 pose; // yaw, pitch, roll, jaw opening
    uniform vec4 motion; // breathing, phase, amplitude, head sway
    out vec2 uv;
    const vec2 center = vec2(561.,701.);
    const float lens = 3600.;

    float bell(vec2 p, float x, float y, float w, float h) {
      vec2 d = (p-vec2(x,y))/vec2(w,h);
      return exp(-.5*dot(d,d));
    }
    mat2 rotation(float angle) {
      float s=sin(angle), c=cos(angle);
      return mat2(c,s,-s,c);
    }
    vec3 world(vec2 p, float z) {
      return vec3((p-center)*(1.-z/lens),z);
    }
    vec3 turn(vec3 p) {
      p.xz=rotation(-pose.x)*p.xz;
      p.yz=rotation(-pose.y)*p.yz;
      p.xy=rotation(pose.z)*p.xy;
      return p;
    }
    void main() {
      // A single triangle for the background, an indexed 112 x 140 grid for Nora.
      if (room) {
        vec2 q=vec2(gl_VertexID==1?2.:0.,gl_VertexID==2?2.:0.);
        gl_Position=vec4(q*vec2(2.,-2.)+vec2(-1.,1.),0.,1.);
        uv=q*center*2.;
        return;
      }
      vec2 p=vec2(gl_VertexID%113, gl_VertexID/113)/vec2(112.,140.)*center*2.;
      uv=p;
      float neck=625.+.32*(p.x-485.);
      float head=1.-smoothstep(neck-45.,neck+32.,p.y);
      float tail=(1.-smoothstep(340.,485.,p.x))*(1.-smoothstep(765.,915.,p.y))*smoothstep(95.,380.,p.y);
      float hair=max(tail,(1.-smoothstep(265.,380.,p.x))*(1.-smoothstep(320.,620.,p.y-.35*(p.x-340.))));
      vec2 d=(p-vec2(642.,366.))/vec2(274.,337.);
      float skull=235.*sqrt(max(.018,1.-dot(d,d)));
      float face=skull+76.*bell(p,749.,433.,92.,164.)+68.*bell(p,772.,520.,28.,43.)
        +43.*bell(p,729.,605.,65.,64.)-21.*bell(p,665.,438.,50.,23.)-28.*bell(p,799.,455.,33.,19.);
      float body=44.+241.*bell(p,560.,1070.,430.,495.)+90.*bell(p,290.,965.,146.,172.);
      vec3 rest=world(p,mix(mix(body,face,head),-105.,hair));
      vec3 pivot=world(vec2(562.),50.);
      vec3 cranium=turn(rest-pivot)+pivot;
      cranium.xy+=vec2(motion.w,-3.2*motion.x);
      cranium.y+=pose.w*bell(p,709.,650.,70.,26.);
      float inhale=motion.x*(1.-smoothstep(925.,1480.,p.y));
      vec3 torso=rest+inhale*vec3((p.x-548.)*.0065,-4.6-5.2*bell(p,395.,798.,290.,260.),
        8.1-3.8*bell(p,292.,921.,220.,307.));
      vec3 q=mix(torso,cranium,head);
      if (hair>0.) {
        vec3 root=world(vec2(467.,163.),0.);
        float delay=clamp((p.y-153.)/700.,0.,1.);
        float lag=motion.y*3.-1.7*delay;
        vec3 strand=rest-root;
        strand.yz=rotation(-.012*sin(3.*motion.y-delay)*motion.z)*strand.yz;
        strand.xy=rotation((.012*sin(lag)+.009*sin(2.*motion.y-delay))*motion.z+.45*pose.z)*strand.xy;
        strand+=root+(turn(root-pivot)+pivot-root)*(1.-delay*.85);
        strand.y-=2.5*motion.x;
        q=mix(q,strand,hair);
      }
      gl_Position=vec4(q.xy*vec2(1.,-1.)/center,0.,1.-q.z/lens);
    }`;

  const fragment = `#version 300 es
    precision highp float;
    uniform sampler2D art;
    uniform bool room;
    uniform vec4 eyes; // direction, strength, lowered lid, closed lid
    uniform vec4 lips; // first and second cel, interpolation, strength
    uniform vec4 light; // time, monitor, LED intensity, hot GPU
    uniform vec3 signalColor;
    in vec2 uv;
    out vec4 color;
    const vec2 size=vec2(2244.,1664.);
    vec4 sampleArt(vec2 p) { return texture(art,p/size); }
    void main() {
      if (room) {
        vec3 sky=sampleArt(uv+vec2(1122.,0.)).rgb;
        float pulse=.055*sin(light.x*6.+uv.y*.023)+.03*sin(light.x*10.-uv.y*.057);
        color=vec4(sky*(1.+pulse*max(sky.r,sky.b)),1.);
        return;
      }
      color=sampleArt(uv);
      if (color.a<.001) discard;
      // The two expression strips have soft skin margins baked into the artwork.
      vec2 e=uv-vec2(600.,364.);
      if (e.x>1. && e.x<271. && e.y>1. && e.y<143.) {
        e.y+=1408.;
        color.rgb=mix(color.rgb,sampleArt(e+vec2(eyes.x*272.,0.)).rgb,eyes.y);
        color.rgb=mix(color.rgb,sampleArt(e+vec2(272.,0.)).rgb,eyes.z);
        color.rgb=mix(color.rgb,sampleArt(e+vec2(544.,0.)).rgb,eyes.w);
      }
      vec2 m=uv-vec2(640.,540.);
      if (m.x>1. && m.x<159. && m.y>1. && m.y<103. && lips.w>0.) {
        m.y+=1556.;
        vec3 a=sampleArt(m+vec2(lips.x*160.,0.)).rgb;
        vec3 b=sampleArt(m+vec2(lips.y*160.,0.)).rgb;
        color.rgb=mix(color.rgb,mix(a,b,lips.z),lips.w);
      }
      vec2 nearEye=(uv-vec2(785.,450.))/vec2(156.,221.);
      color.rgb+=vec3(.012,.016,.044)*light.y*exp(-.5*dot(nearEye,nearEye));
      vec2 ear=(uv-vec2(509.,328.))/vec2(72.,33.);
      vec2 collar=(uv-vec2(541.,767.))/vec2(18.,58.);
      float led=exp(-dot(ear,ear))+exp(-dot(collar,collar));
      led*=smoothstep(.08,.45,color.b-color.g);
      color.rgb=mix(color.rgb,signalColor,led*light.z);
      color.rgb+=vec3(.32,.09,0.)*light.w*exp(-dot(collar,collar));
    }`;

  function renderer(canvas, image) {
    const gl = canvas.getContext("webgl2", { alpha: false, antialias: false, depth: false });
    if (!gl || gl.getParameter(gl.MAX_TEXTURE_SIZE) < image.width) throw Error("WebGL 2 unavailable");
    const program = gl.createProgram();
    function attach(type, source) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    attach(gl.VERTEX_SHADER, vertex);
    attach(gl.FRAGMENT_SHADER, fragment);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    const u = {};
    for (const key of ["room", "pose", "motion", "eyes", "lips", "light", "signalColor"]) {
      u[key] = gl.getUniformLocation(program, key);
    }
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    for (const axis of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) {
      gl.texParameteri(gl.TEXTURE_2D, axis, gl.CLAMP_TO_EDGE);
    }
    const triangles = [];
    for (let y = 0; y < 140; y++) {
      for (let x = 0; x < 112; x++) {
        const i = y * 113 + x;
        triangles.push(i, i + 1, i + 113, i + 114, i + 113, i + 1);
      }
    }
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(triangles), gl.STATIC_DRAW);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    if (gl.getError() !== gl.NO_ERROR) throw Error("Could not load the portrait texture");
    return frame => {
      gl.uniform4fv(u.pose, frame.pose);
      gl.uniform4fv(u.motion, frame.motion);
      gl.uniform4fv(u.eyes, frame.eyes);
      gl.uniform4fv(u.lips, frame.lips);
      gl.uniform4fv(u.light, frame.light);
      gl.uniform3fv(u.signalColor, frame.signal);
      gl.uniform1i(u.room, 1);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      gl.uniform1i(u.room, 0);
      gl.drawElements(gl.TRIANGLES, triangles.length, gl.UNSIGNED_SHORT, 0);
    };
  }
  const ease = x => {
    const u = Math.min(1, Math.max(0, x));
    return u * u * (3 - 2 * u);
  };
  const hold = (t, a, b, c, d) => ease((t - a) / (b - a)) * ease((d - t) / (d - c));
  const signals = {
    thinking: [.55, .64, 1], tool: [.32, 1, .74], approval: [1, .75, .28],
    error: [1, .17, .23], talking: [.87, .7, 1], happy: [1, .49, .89],
  };
  // Index zero in the lip strip is a smile. A negative index means resting lips.
  const syllables = [1, 2, 3, 2, 1, -1, 4, 5, 4, 1, 2, 1, -1, 1, 3, 2, 1, 4, 5, 1, -1];
  const jaw = [0, 1, 3, 7, 1, 5, 2];
  function speech(ms) {
    const step = ms / 104;
    const at = Math.floor(step) % syllables.length;
    const a = syllables[at], b = syllables[(at + 1) % syllables.length];
    const blend = ease((step % 1 - .42) / .58);
    const lips = a < 0 ? [b, b, 0, blend] : b < 0 ? [a, a, 0, 1 - blend] : [a, b, blend, 1];
    return { lips, open: (jaw[a] || 0) * (1 - blend) + (jaw[b] || 0) * blend };
  }

  // The breathing clock continues across chat events. Only the expression clock resets.
  function direct(sprite, state, now, still) {
    const start = now < sprite.flashUntil ? sprite.flashSince : sprite.since;
    const t = still ? 0 : (now - start) / 1000;
    const phase = still ? 0 : (now - sprite.born) * Math.PI / 6000;
    const rest = state === "sleeping" || state === "offline";
    const power = still ? 0 : state === "offline" ? .25 : rest ? .65 : 1;
    const breath = power * (.5 - .5 * Math.cos(3 * phase + .14 * Math.sin(phase)));
    const pulse = power * (.67 * Math.sin(4 * phase) + .33 * Math.sin(7 * phase));
    const typing = !still && state === "idle" && now < sprite.typingUntil;
    const reading = !still && now < sprite.readUntil && ["idle", "thinking", "talking"].includes(state);
    let eyes = 0, weight = 0, lowered = 0, shut = 0, lips = [0, 0, 0, 0];
    let side = 0, down = 0, tilt = 0, pitch = 0, open = 0;
    const gaze = (cel, amount = 1) => { eyes = cel; weight = amount; };
    const mouth = (cel, amount = 1) => { lips = [cel, cel, 0, amount]; };
    switch (state) {
      case "idle": {
        const beat = t % 12;
        side = hold(beat, 1.61, 2.26, 3.34, 4.05);
        down = hold(beat, 7.18, 7.92, 8.34, 9.25);
        lowered = hold(beat, 7.17, 7.27, 8.55, 8.7);
        gaze(0, hold(beat, 1.57, 1.61, 3.35, 3.39));
        const smile = hold(beat, 3.65, 4.64, 5.6, 6.8) + .42 * hold(beat, 8.42, 9.4, 10, 11.28);
        mouth(0, smile);
        tilt = -.017 * smile;
        pitch = -.011 * smile;
        break;
      }
      case "thinking": {
        const beat = t % 8.6;
        const up = hold(beat, 2.15, 2.65, 3.82, 4.33);
        const check = hold(beat, 5.4, 5.93, 6.52, 7.11);
        down = .63 - 1.22 * up - .6 * check;
        side = .55 + .34 * up - .5 * check;
        tilt = -.016 * up;
        if (beat > 2.1 && beat < 4.06) gaze(4);
        else if (beat < 5.4 || beat > 6.76) gaze(3);
        mouth(0, .63 * check);
        break;
      }
      case "talking": {
        const beat = t % 6.9;
        side = hold(beat, 1.4, 1.91, 2.14, 2.64) + .7 * hold(beat, 4.9, 5.32, 5.6, 6.05);
        if (beat > 1.36 && beat < 2.25) gaze(0);
        if (beat > 4.88 && beat < 5.72) gaze(3);
        if (still) mouth(2);
        else if (now < sprite.mouthUntil) {
          const elapsed = now - sprite.phraseSince;
          const voice = speech(elapsed);
          lips = voice.lips;
          const strength = ease((sprite.mouthUntil - now) / 60);
          lips[3] *= strength;
          open = voice.open * strength;
          pitch = .024 * hold(elapsed % 2200, 0, 210, 270, 620);
          tilt = -.011 * hold(elapsed % 2200, 640, 1080, 1370, 2040);
        } else mouth(0, .52);
        break;
      }
      case "tool":
        side = .84;
        down = .65 + .31 * Math.sin(t * 3);
        gaze(t % 2.8 < 1.75 ? 3 : 0);
        break;
      case "approval":
        gaze(5, still ? 1 : 1 - hold(t % 6, 2.7, 2.85, 4.9, 5.04));
        tilt = -.017;
        pitch = -.021;
        break;
      case "reflecting":
        shut = 1;
        tilt = -.012;
        mouth(0, .81);
        break;
      case "happy": {
        const delight = hold(t % 5, .1, .32, .72, 1.17);
        if (!still && delight > 0) gaze(7, delight);
        pitch = -.021 * delight;
        tilt = -.023;
        mouth(still || delight > .2 ? 6 : 8);
        break;
      }
      case "error":
        gaze(6);
        mouth(7);
        side = .38 * Math.sin(t * 9) * Math.exp(-t * 2);
        break;
      case "sleeping":
      case "offline":
        down = .8;
        shut = 1;
        break;
    }
    if (typing || reading) {
      const vertical = reading ? sprite.messageY : 1;
      side = .7;
      down = vertical * .84;
      lowered = 0;
      gaze(vertical > .4 ? 3 : 0);
      if (typing) { mouth(0, .6); tilt = -.01; }
    }
    if (!still && !shut && eyes !== 7) {
      const blink = (now - sprite.blink) / 1000;
      lowered = Math.max(lowered, hold(blink, 0, .055, .17, .248));
      shut = hold(blink, .035, .082, .129, .211);
    }
    return {
      pose: [.036 * side + .012 * down + .005 * Math.sin(2 * phase),
        pitch + .048 * down + .012 * side + .005 * Math.sin(3 * phase),
        tilt + .011 * side + .014 * down + .004 * Math.sin(2 * phase), open],
      motion: [breath, phase, power, 1.7 * Math.sin(phase * 2) * power],
      eyes: [eyes, weight, lowered, shut], lips,
      signal: signals[state] || [.94, .37, 1],
      light: [phase, side + .38 * down, rest ? 0 : (signals[state] ? .81 : .22) + .16 * pulse,
        sprite.hot && state !== "offline" ? 1 : 0],
    };
  }

  window.createAfterHours = async function (canvas, failed) {
    const image = new Image();
    image.src = window.noraArt;
    await image.decode();
    const draw = renderer(canvas, image);
    canvas.addEventListener("webglcontextlost", failed, { once: true });
    let last, pose;
    return (sprite, state, now, still) => {
      const frame = direct(sprite, state, now, still);
      // Ease the head through state changes without delaying the eyes or jaw.
      if (pose && !still) {
        const blend = 1 - Math.exp(-(now - last) / 95);
        for (let i = 0; i < 3; i++) frame.pose[i] = pose[i] + blend * (frame.pose[i] - pose[i]);
      }
      pose = frame.pose;
      last = now;
      draw(frame);
    };
  };
})();
