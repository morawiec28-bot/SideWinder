with open("app.py", "r") as f:
    lines = f.readlines()

# Remove the sidebar toggle
new_lines = []
skip = False
for line in lines:
    if 'show_chat = st.sidebar.toggle("🐍 Show SideWinder Chat", value=True)' in line:
        continue
    if 'if show_chat:' in line:
        skip = True
        continue
    if skip and 'with col_main:' in line:
        skip = False
        new_lines.append('col_main = st.container()\nwith col_main:\n')
        continue
    if not skip:
        new_lines.append(line)

# Now chop off everything starting at # --- SideWinder Chat Panel ---
final_lines = []
for line in new_lines:
    if '# --- SideWinder Chat Panel ---' in line:
        break
    final_lines.append(line)

with open("app.py", "w") as f:
    f.writelines(final_lines)
