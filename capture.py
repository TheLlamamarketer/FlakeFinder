import subprocess
import time

nis = r"C:\\Program Files\\NIS-elements\\nis_br.exe"

def capture(index):
    path = fr"C:\Users\localadmin\Desktop\Scan2\test1\latest{index}.tif"
    path = path.replace("\\", "\\\\")
    command = f'CaptureFast(); ImageSaveAs("{path}", 2, 0); CloseCurrentDocument(2);'
    return subprocess.run([nis, "-c", command])

time_spent = []
for i in range(10):

    start = time.perf_counter()
    capture(i)
    #subprocess.run([nis, "-c", fr'Capture(); ImageSaveAs("C:\Users\localadmin\Desktop\Scan2\test1\latest{i}.tif", 2, 0); CloseCurrentDocument(2);'])
    aquisition_time = time.perf_counter() - start

    time.sleep(1)
    time_spent.append(aquisition_time)

    print("Image", i, aquisition_time)

print(sum(time_spent)/len(time_spent))