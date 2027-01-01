"""Browse a saved catalogue without opening devices. Exports retain historical coordinates."""
import argparse
import csv
import json
from pathlib import Path


class Results:
    def __init__(self, path):
        self.path=Path(path)
        self.summary=json.loads((self.path/'summary.json').read_bytes())
        self.rows=json.loads((self.path/'candidates.json').read_bytes())
        self.fields=json.loads((self.path/'fields.json').read_bytes())

    def select(self, layer='', length=0., confidence=0.):
        return [r for r in self.rows if (not layer or r['layer']==layer)
                and r['length_um']>=length and r['confidence']>=confidence]

    def target(self,row,mount,pose,slot):
        identity=self.summary.get('mounting')
        if not mount or not identity or identity.get('id')!=mount:
            raise ValueError('Historical field. Verify original mounting ID before revisit')
        if identity.get('objective_slot')!=slot or pose['rotation_unit']!=3 or identity.get('angle_deg')!=pose['rotation']:
            raise ValueError('Restore acquisition objective slot and verified degree rotation')
        if 'x_mm' not in row:
            raise ValueError('Missing stage readback')
        # Historical focus is never a motion target.
        return dict(x_mm=row['x_mm'],y_mm=row['y_mm'])

    def export(self,selected,path):
        with Path(path).open('x',newline='') as stream:
            writer=csv.writer(stream)
            writer.writerow(['source','id','x_mm','y_mm','z_um','historical'])
            for row in selected:
                if 'x_mm' in row:
                    writer.writerow([self.summary['source'],row['id'],row['x_mm'],row['y_mm'],row['z_um'],True])



def browser(data):
    from PyQt6.QtWidgets import (QWidget,QHBoxLayout,QVBoxLayout,QLabel,QLineEdit,QComboBox,
        QListWidget,QPushButton,QCheckBox,QFileDialog,QApplication,QMessageBox,QAbstractItemView)
    from PyQt6.QtGui import QPixmap,QPainter,QPen,QColor,QImage
    from PyQt6.QtCore import Qt
    from flakefinder.imaging.images import read_image,preview_pixels

    window=QWidget()
    window.setWindowTitle('Recorded fields | historical stage coordinates')
    layout=QVBoxLayout(window)
    toolbar=QHBoxLayout()
    layout.addLayout(toolbar)
    layer=QComboBox()
    layer.addItems(['']+sorted(set(r['layer'] for r in data.rows)))
    length=QLineEdit('0')
    score=QLineEdit('0')
    overlay=QCheckBox('Layer masks')
    for title,widget in [('Layer',layer),('Length >= um',length),('Similarity >=',score),('',overlay)]:
        toolbar.addWidget(QLabel(title))
        toolbar.addWidget(widget)
    content=QHBoxLayout()
    layout.addLayout(content)
    listing=QListWidget()
    listing.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    scene=QLabel()
    crop=QLabel()
    for widget in [listing,scene,crop]:
        content.addWidget(widget)
    detail=QLabel()
    detail.setWordWrap(True)
    detail.setTextFormat(Qt.TextFormat.PlainText)
    layout.addWidget(detail)
    filtered=[]
    base=QPixmap(str(data.path/'overview.png'))
    fit=Qt.AspectRatioMode.KeepAspectRatio
    scaling=Qt.TransformationMode.SmoothTransformation

    def selected():
        return [filtered[listing.row(item)] for item in listing.selectedItems()]

    def show(*_):
        if not selected():
            scene.clear()
            crop.clear()
            detail.setText('No matches')
            return
        r=selected()[0]
        detail.setText(json.dumps(r))
        crop.setPixmap(QPixmap(str(data.path/'crops'/r['crop'])).scaled(320,320,fit,scaling))
        display=base.copy()
        if display.isNull():
            return
        painter=QPainter(display)
        if overlay.isChecked():
            painter.setOpacity(.55)
            mask=QImage(str(data.path/'layers.png')).convertToFormat(QImage.Format.Format_Indexed8)
            mask.setColorTable([0]+[QColor.fromHsv((i*73)%360,220,255).rgba() for i in range(1,256)])
            painter.drawImage(0,0,mask)
            painter.setOpacity(1.)
        painter.setPen(QPen(QColor('yellow'),7))
        x,y=r['overview_px']
        painter.drawEllipse(x-32,y-32,64,64)
        painter.end()
        scene.setPixmap(display.scaled(540,540,fit,scaling))

    def apply():
        try:
            subset=data.select(layer.currentText(),float(length.text()),float(score.text()))
        except ValueError:
            detail.setText('Enter numeric thresholds')
            return
        listing.clear()
        filtered[:]=subset
        listing.addItems([f"#{r['id']}  {r['layer']}   {r['length_um']:.1f} um" for r in subset])
        if subset:
            listing.setCurrentRow(0)
        show()

    def original():
        if not selected():
            return
        field=data.fields[selected()[0]['field']]
        try:
            path=next(Path(v) for v in field['sources'] if v and Path(v).is_file())
            rgb=preview_pixels(read_image(path))
            h,w=rgb.shape[:2]
            image=QImage(rgb.tobytes(),w,h,3*w,QImage.Format.Format_RGB888).copy()
            scene.setPixmap(QPixmap.fromImage(image).scaled(540,540,fit,scaling))
        except (StopIteration,OSError,ValueError,RuntimeError) as err:
            QMessageBox.warning(window,'Source unavailable',str(err) or 'Restore the recorded source files')

    def export():
        path,_=QFileDialog.getSaveFileName(window,'Historical targets','','CSV (*.csv)')
        if path:
            try:
                data.export(selected(),path)
            except OSError as err:
                QMessageBox.warning(window,'Select a new file',str(err))

    def copy():
        if selected() and 'x_mm' in selected()[0]:
            r=selected()[0]
            QApplication.clipboard().setText(f"Historical XY mm, Z um: {r['x_mm']}, {r['y_mm']}, {r['z_um']}")

    listing.itemSelectionChanged.connect(show)
    overlay.toggled.connect(show)
    actions=QHBoxLayout()
    layout.addLayout(actions)
    for title,command in [('Apply',apply),('Original',original),('Overview',show),('Copy XY/Z',copy),('Export selection',export)]:
        button=QPushButton(title)
        button.clicked.connect(command)
        actions.addWidget(button)
    apply()
    return window


def main(argv=None):
    from PyQt6.QtWidgets import QApplication
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    data=Results(p.parse_args(argv).folder)
    app=QApplication.instance() or QApplication([])
    view=browser(data)
    view.show()
    return app.exec()
