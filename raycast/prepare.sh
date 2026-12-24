set -eu
mkdir -p assets
icons=node_modules/@lobehub/icons-static-png
for icon in claude-color antigravity-color gemini-color; do
  cp "$icons/dark/$icon.png" assets/
done
cp "$icons/dark/openai.png" assets/openai.png
cp "$icons/light/openai.png" assets/openai-light.png
cp "$icons/dark/codex-color.png" assets/icon.png
cp ../agent_limits.py ../limits_dashboard.py ../codex_limits.py ../limits_snapshot.py assets/
swiftc -module-cache-path ../.work/swift-cache Render.swift -o assets/render
