import time
import sys
import paramiko

def main():
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    print("[INFO] Connecting to Pi...")
    client.connect('192.168.1.139', username='pi', password='IwiKWuh2K')
    
    # We want to run aseqdump -p 128:1
    print("[INFO] Starting aseqdump on Pi. Please trigger fader movement, channel name changes, and meters in Cubase now!")
    stdin, stdout, stderr = client.exec_command('aseqdump -p 128:1')
    
    # Read output with a timeout
    start_time = time.time()
    channel = stdout.channel
    channel.setblocking(0)
    
    try:
        while time.time() - start_time < 20.0:
            if channel.recv_ready():
                data = channel.recv(4096)
                if data:
                    sys.stdout.write(data.decode('utf-8', errors='ignore'))
                    sys.stdout.flush()
            if channel.recv_stderr_ready():
                err = channel.recv_stderr(4096)
                if err:
                    sys.stderr.write(err.decode('utf-8', errors='ignore'))
                    sys.stderr.flush()
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("\n[INFO] Interrupted by user.")
    finally:
        print("\n[INFO] Stopping aseqdump...")
        client.close()

if __name__ == "__main__":
    main()
