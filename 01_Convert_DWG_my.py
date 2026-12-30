import glob
from pyautocad import Autocad, APoint
import os

in_data = 'IN'
out_data = 'OUT'

# создание каталога
if not os.path.exists(in_data):
    os.mkdir(in_data)
    print('Каталог успешно создан', in_data)
else:
    print('Каталог ' + in_data + " уже есть")


if not os.path.exists(out_data):
    os.mkdir(out_data)
    print('Каталог успешно создан', out_data)
else:
    print("Каталог " + out_data + " уже есть")

# print(os.path.abspath(in_data))

paths = glob.glob('IN/*.dwg')

# print(paths)

for f in paths:
    # print("++++++++++++++++++++++++++++++")
    # print(f)
    print((os.path.abspath(f)))
    """ open Document"""
    acad = Autocad()
    acad.app.Documents.open(os.path.abspath(f))
#
#     # acad.doc.SendCommand("_-PLOT" paramerets)
#     exportFile ="new2.bmp"
#     doc = acad.ActiveDocument
#     print(dir(doc))
#     doc.Export('exportFile', 'bmp')
#
#
#
#     # num_cols = xl_sheet.ncols  # Number of columns
#     # idx = 1
#     #
#     # acad = win32com.client.Dispatch("AutoCAD.Application")
#     #
#     # doc = acad.ActiveDocument  # Document object
#     # print(dir(doc))
#     # doc.Export('exportFile','bmp')
#     # print("MODEL SPACE")
#     # count=0



