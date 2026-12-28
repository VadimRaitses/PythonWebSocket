import asyncio
import tkinter as tk
from tkinter import messagebox

from insights import MyServer


def main():
    root = tk.Tk()
    root.title("WebSocket chat")
    loop = asyncio.new_event_loop()
    server = MyServer()
    task = None
    closing = False

    def start():
        nonlocal task
        task = loop.create_task(server.start())
        start_button.config(state="disabled")
        stop_button.config(state="normal")

    def stop():
        if task and not task.done():
            task.cancel()
        stop_button.config(state="disabled")

    def quit_app():
        nonlocal closing
        closing = True
        stop()

    def tick():
        nonlocal task
        loop.call_soon(loop.stop)
        loop.run_forever()
        if task and task.done():
            if not task.cancelled() and task.exception():
                messagebox.showerror("Server error", str(task.exception()))
            task = None
            start_button.config(state="normal")
            stop_button.config(state="disabled")
        if closing and task is None:
            root.destroy()
        else:
            root.after(10, tick)

    start_button = tk.Button(root, text="Start server", command=start)
    stop_button = tk.Button(root, text="Stop server", command=stop, state="disabled")
    start_button.pack()
    stop_button.pack()
    root.protocol("WM_DELETE_WINDOW", quit_app)
    tick()
    root.mainloop()
    loop.close()


if __name__ == "__main__":
    main()
