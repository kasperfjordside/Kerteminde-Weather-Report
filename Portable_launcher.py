"""Show a completion/error dialog for manual runs; preserve CLI for automation."""
import sys
import tkinter as tk
from tkinter import messagebox
from Kerteminde_Weather_Report import main

def notice(title,message,error=False):
    root=tk.Tk(); root.withdraw()
    try: (messagebox.showerror if error else messagebox.showinfo)(title,message,parent=root)
    finally: root.destroy()

if __name__=='__main__':
    manual=len(sys.argv)==1
    try: result=main()
    except Exception as exc:
        print(f'Report failed: {exc}',file=sys.stderr)
        if manual: notice('Kerteminde Weather Report 2.6',f'Report failed: {exc}',True)
        sys.exit(1)
    if manual:
        if result:
            message='Report saved in:\n'+result['output']+'\n\n'+result['clipboard']
            if result['missing']: message+='\n\nMissing (blank cells): '+', '.join(result['missing'])+'\nCheck before pasting: blank cells may overwrite existing values.'
            if not result['graph_ok']: message+='\nGraph not saved; report and Excel files are available.'
            notice('Kerteminde Weather Report 2.6',message)
        else: notice('Kerteminde Weather Report 2.6','Cancelled; no new report saved.')
