<h1>spiderlily-ascii</h1>

<p>Real-time generative Python ASCII animation of red spider lilies (<em>Lycoris radiata</em>) rendered with a <strong>320&times;135 vectorized glyph matrix</strong>, selective multi-scale neon bloom, drifting ember particles, C&sup2; Cubic B&eacute;zier cinematic camera, interactive Synthwave HUD, and optional synced <code>.lrc</code> ASCII-art terminal lyrics.</p>

<p>Rendered with bilinear detail sampling, local contrast normalization for background flowers, and shaded ASCII characters (<code> .'`:-~=+*xX#%@</code>).</p>

<p><img src="preview.gif" alt="preview"></p>

<h2>Usage</h2>

<pre><code class="language-bash">pip install -r requirements.txt
python spider_lily_ascii.py</code></pre>

<p>The animation starts <strong>paused</strong> so you can adjust sliders or hide the HUD before recording. Press <strong><code>Space</code></strong> to start.</p>

<p>Optional vertical 9:16 TikTok MP4 export (requires <code>ffmpeg</code> in <code>PATH</code>):</p>

<pre><code class="language-bash">python export_tiktok.py</code></pre>

<h2>Controls</h2>

<p>While the animation is running, you can control playback, visuals, and camera in real time via the HUD sliders or keyboard shortcuts:</p>

<ul>
  <li><strong><code>Space</code></strong> &mdash; Pauses or resumes the animation and audio.</li>
  <li><strong><code>H</code></strong> &mdash; Completely hides or shows the HUD control panel.</li>
  <li><strong><code>V</code></strong> &mdash; Smoothly toggles the cinematic Cubic B&eacute;zier auto-camera on or off.</li>
  <li><strong><code>T</code></strong> &mdash; Restarts the simultaneous bloom animation (and audio) from the beginning.</li>
  <li><strong><code>R</code></strong> &mdash; Triggers a wind gust and neon energy pulse.</li>
  <li><strong><code>C</code></strong> &mdash; Cycles color palettes (<code>Neon Original</code>, <code>Cyber Rosa</code>, <code>Carmesim Puro</code>, <code>Ciano Gelo</code>, <code>Roxo Synth</code>).</li>
  <li><strong><code>B</code></strong> &mdash; Toggles the selective neon bloom on or off.</li>
  <li><strong><code>E</code></strong> &mdash; Toggles floating sparks and dust motes on or off.</li>
  <li><strong><code>M</code></strong> &mdash; Mutes or unmutes background audio.</li>
  <li><strong><code>L</code></strong> &mdash; Hot-reloads the local <code>unravel.lrc</code> lyrics file.</li>
  <li><strong><code>S</code></strong> &mdash; Saves a PNG screenshot to <code>captures/</code>.</li>
  <li><strong><code>0</code></strong> &mdash; Resets all sliders to the default preset.</li>
  <li><strong><code>Esc</code> / <code>Q</code></strong> &mdash; Closes the animation window.</li>
</ul>

<h2>Default Preset</h2>

<ul>
  <li><strong>Velocidade:</strong> <code>0.35x</code></li>
  <li><strong>Vento:</strong> <code>1.75x</code></li>
  <li><strong>Turbul&ecirc;ncia:</strong> <code>1.70x</code></li>
  <li><strong>Zoom:</strong> <code>1.00x</code></li>
  <li><strong>Brilho Neon:</strong> <code>1.00x</code></li>
  <li><strong>Fa&iacute;scas:</strong> <code>100%</code></li>
  <li><strong>Contraste:</strong> <code>1.00x</code></li>
</ul>

<h2>Synced Lyrics (.lrc)</h2>

<p>Place any standard <code>[mm:ss.xx]</code> synced lyrics file named <code>unravel.lrc</code> in the project folder and press <strong><code>L</code></strong> to reload live. Lyrics are rendered as static neon ASCII art in the upper-left sky and smoothly shrink when the camera zooms into flower details.</p>

<h2>Files</h2>

<ul>
  <li><code>spider_lily_ascii.py</code> &mdash; Main generative animation, vectorized ASCII renderer, neon bloom, C&sup2; camera, HUD, and <code>.lrc</code> ASCII lyrics engine</li>
  <li><code>spider_lily_ascii_v1_backup.py</code> &mdash; Earlier high-detail snapshot before the bloom-in and camera director updates</li>
  <li><code>export_tiktok.py</code> &mdash; Headless 1080&times;1920 (9:16) MP4 exporter via <code>ffmpeg</code> pipe</li>
  <li><code>make_gif.py</code> &mdash; Generates <code>preview.gif</code></li>
  <li><code>preview.gif</code> &mdash; Sample output</li>
  <li><code>image_76f7be.png</code> &mdash; Reference spider lily image</li>
  <li><code>requirements.txt</code> &mdash; Dependencies (<code>numpy</code>, <code>Pillow</code>, <code>pygame</code>)</li>
</ul>
