"""Offline rehearsal in temporary Git worktrees. No project, network or credentials needed.
Python 3.10+, git 2.30+. Run: python3 -B check_z44.py
"""
import os
import subprocess
import tempfile
from pathlib import Path

def check(ok, label):
    if not ok:
        raise AssertionError(label)
    print("OK", label)

def run(root):
    main = root / "repo"
    main.mkdir()
    env = {k: os.environ[k] for k in ("PATH","SystemRoot","SYSTEMROOT","TEMP","TMP") if k in os.environ}
    env.update(HOME=str(root), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    def git(path,*args,ok=True):
        r=subprocess.run(["git","-c","user.name=Fixture","-c","user.email=test@example.invalid",
                          "-c","commit.gpgSign=false","-c","core.autocrlf=false",
                          "-c","core.hooksPath="+str(root/"no-hooks"),*args],
                         cwd=path,env=env,text=True,capture_output=True,timeout=15)
        if ok and r.returncode:
            raise RuntimeError(r.stderr or r.stdout)
        return r.stdout.strip() if ok else r.returncode

    def commit(path, filename, data):
        (path/filename).write_text(data,encoding="utf-8")
        git(path,"add","--",filename)
        git(path,"commit","-qm","fixture "+filename)
        return git(path,"rev-parse","HEAD")

    def branch(name, base):
        path=root/name
        git(main,"worktree","add","-q","-b",name,str(path),base)
        return path

    def paths(repo,a,b):
        # --no-renames exposes both old and new names. -z preserves whitespace.
        return {x for x in git(repo,"diff","-z","--no-renames","--name-only",a,b).split(chr(0)) if x}

    git(main,"init","-q","-b","main")
    base=commit(main,"editor.py","MODE = 'base'\n")
    a,b=branch("collision-a",base),branch("collision-b",base)
    ca=commit(a,"editor.py","MODE = 'screen'\n")
    cb=commit(b,"editor.py","MODE = 'image'\n")
    check(paths(a,base,ca)&paths(b,base,cb)=={"editor.py"},"same path in separate worktrees")
    conflict=branch("conflict-demo",ca)
    code=git(conflict,"merge","--no-edit",cb,ok=False)
    check(code!=0 and git(conflict,"diff","--name-only","--diff-filter=U")=="editor.py",
          "real Git conflict reproduced on synthetic code")
    git(conflict,"merge","--abort")

    # Six proposed scopes, one overlap. The actual RemLab paths are unknown.
    scopes={"p1":{"box.py","editor.py"},"p2":{"editor.py"},"p3":{"patch.py"},
            "p4":{"wall.py"},"p5":{"test_flow.py"},"p6":{"history.py"}}
    overlaps=[(a,b) for a in scopes for b in scopes if a<b and scopes[a]&scopes[b]]
    check(overlaps==[("p1","p2")],"single contested file identified")
    scopes["p1"].remove("editor.py")
    check(sum(map(len,scopes.values()))==len(set.union(*scopes.values())),"one writer per path")

    # The integrator owns the common boundary. Its consumers branch from this SHA.
    lead=branch("p2",base)
    interface=commit(lead,"editor.py",
        "def edit(grid, box, value):\n"
        "    from box import cells\n    from patch import apply\n    from history import save\n"
        "    return apply(grid, cells(box), value), save(grid)\n")
    files={
      "p1":("box.py","def cells(box):\n    x0,y0,x1,y1=box\n    return [(x,y) for x in range(x0,x1) for y in range(y0,y1)]\n"),
      "p3":("patch.py","def apply(grid, cells, value):\n    result=[r[:] for r in grid]\n    for x,y in cells: result[x][y]=value\n    return result\n"),
      "p4":("wall.py","DEFERRED_WALL = True\n"),
      "p5":("test_flow.py",
             "from editor import edit\n"
             "g=[[1,2,3],[4,5,6],[7,8,9]]\n"
             "out,old=edit(g,(1,0,3,1),0)\n"
             "assert out==[[1,0,0],[4,5,6],[7,8,9]], 'wrong region'\n"
             "assert old==g and old is not g and old[0] is not g[0]\n"),
      "p6":("history.py","def save(grid):\n    return [r[:] for r in grid]\n")}
    commits={}
    for owner,(filename,data) in files.items():
        wt=branch(owner,interface)
        commits[owner]=commit(wt,filename,data)
        check(paths(wt,interface,commits[owner])==scopes[owner],owner+" diff inside declared scope")
    merged=branch("integration",interface)
    for owner in ("p1","p3","p5","p6"):
        git(merged,"merge","--no-ff","--no-edit","-q",commits[owner])
    first=git(merged,"rev-parse","HEAD")
    check(not (merged/"wall.py").exists() and git(merged,"merge-base","--is-ancestor",commits["p4"],first,ok=False)==1,
          "K9 excluded from first candidate")

    def flow(sha, name):
        # Only the tiny test fixture created here is executed.
        import sys
        path=branch(name,sha)
        result=subprocess.run([sys.executable,"-B","-E","test_flow.py"],cwd=path,env=env,
                              text=True,capture_output=True,timeout=10)
        if result.returncode and "AssertionError: wrong region" not in result.stderr:
            raise RuntimeError(result.stderr)
        return result.returncode==0

    check(not flow(first,"check-bad"),"clean merge still fails asymmetric region test")
    repair=branch("p3-repair",commits["p3"])
    filename,data=files["p3"]
    fixed=commit(repair,filename,data.replace("result[x][y]","result[y][x]"))
    git(merged,"merge","--no-ff","--no-edit","-q",fixed)
    candidate=git(merged,"rev-parse","HEAD")
    check(candidate!=first and flow(candidate,"check-fixed"),"new combined SHA passes scope and history checks")
    check(paths(merged,base,candidate)==set.union(*(scopes[w] for w in scopes if w!="p4")),
          "first candidate has only expected files")
    check(not git(merged,"status","--porcelain"),"clean integration worktree")
    # Later candidate is deliberately different, so rerun its acceptance check.
    second=branch("second-candidate",candidate)
    git(second,"merge","--no-ff","--no-edit","-q",commits["p4"])
    later=git(second,"rev-parse","HEAD")
    check(later!=candidate and paths(second,candidate,later)=={"wall.py"} and flow(later,"check-later"),
          "deferred file arrives only in next candidate, previous scenario rerun")
    check(git(main,"rev-parse","HEAD")==base and not git(main,"status","--porcelain"),
          "temporary main untouched")

if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="director-z44-") as temp:
        run(Path(temp).resolve())
