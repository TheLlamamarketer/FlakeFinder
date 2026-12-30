"""Small invented journals; no camera or workstation archive needed."""
import json
from pathlib import Path
import sqlite3

from PIL import Image
import pytest

from flakefinder.datasets import build, flat_matches, query


def save(path, doc):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(doc))


def image(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    Image.new("RGB",(24,18)).save(path)


def meta(scene):
    return dict(width=24,height=18,exposure_us=2000,gain=40,
                recorded_camera_profile=dict(white_balance_rgb=[1,2,3],processing={"scene":scene}))


@pytest.fixture
def history(tmp_path):
    base = tmp_path/"history"
    base.mkdir()
    return base


def snapshot(tmp_path,history,**extra):
    target = tmp_path/"catalogue.sqlite"
    build(target,locations=dict(history=history,**extra),repo=tmp_path/"checkout")
    db = sqlite3.connect(target)
    db.row_factory = sqlite3.Row
    return db


def test_camera_scope_mixed_settings_and_file_aliases(tmp_path,history):
    field = history/"2026-12-17"/"field"
    for name in ("a.png","b.png","c.png"):
        image(field/name)
    save(field/"capture.json",dict(objective=20,specimen="wse2-chip",frames=[
        dict(path="a.tif",metadata=meta(80)),dict(path="b.png",metadata=meta(16)),
        dict(path="c.png"),dict(path="gone.tif",metadata=meta(80))]))
    with snapshot(tmp_path,history) as db:
        frames = list(query(db,linear=True,material="WSe2",objective=20,frames=True))
        assert [Path(f["path"]).name for f in frames]==["a.png"]
        assert frames[0]["scene_scope"]=="mixed"
        assert db.execute("SELECT count(*) FROM checks WHERE status='missing'").fetchone()[0]==1
        assert db.execute("SELECT count(*) FROM checks WHERE status='companion'").fetchone()[0]==1
        ref = db.execute("SELECT * FROM stored_images WHERE path LIKE '%a.png'").fetchone()
        assert (ref["stored_width"],ref["stored_height"])==(24,18)
        assert db.execute("SELECT scene FROM frames WHERE path LIKE '%c.png'").fetchone()[0] is None
        assert db.execute("SELECT count(*) FROM frames").fetchone()[0]==4


def test_reference_does_not_certify_an_unlinked_file(tmp_path,history):
    image(history/"visit"/"shot.png")
    save(history/"visit"/"observation.json",dict(reference_metadata=meta(80),objective=20))
    with snapshot(tmp_path,history) as db:
        assert not list(query(db,linear=True))
        assert db.execute("SELECT count(*) FROM links WHERE role='settings_only'").fetchone()[0]==1
        assert db.execute("SELECT scene_scope FROM coverage").fetchone()[0]=="unknown"


def test_repeated_focus_and_missing_readback(tmp_path,history):
    for folder in ("complete","bad"):
        frames=[]
        for i in range(10):
            image(history/folder/f"{i}.png")
            frames.append(dict(path=f"{i}.png",target_um=i//2,direction="forward",
                               z_um=None if folder=="bad" and i==1 else i//2+.02,
                               metadata=meta(80)))
        save(history/folder/"stack.json",dict(frames=frames,status="complete",objective=20,
             readback_units="um",roi_xywh=[0,0,24,18]))
    with snapshot(tmp_path,history) as db:
        assert len(list(query(db,focus=True)))==2
        assert [d["folder"] for d in query(db,candidate=True)]==["complete"]
        assert [r["positions"] for r in db.execute("SELECT * FROM focus")]==[5,5]
        assert not list(query(db,substrate="PDMS",focus=True))


def test_history_mapping_and_provenance(tmp_path,history):
    from flakefinder.history import PATH_MAP

    save(history/PATH_MAP,{"moves":{"2026-12-17/old":"2026-12-17/renamed"}})
    dest=history/"2026-12-17/renamed"
    save(dest/"stack.json",dict(status="aborted",frames=[]))
    inventory=tmp_path/"checkout/docs/inventory"
    inventory.mkdir(parents=True)
    (inventory/"datasets.csv").write_text("journal\n2026-12-17/old/stack.json\n")
    with snapshot(tmp_path,history) as db:
        row=db.execute("SELECT * FROM datasets WHERE kind='focus'").fetchone()
        assert row["original"]=="2026-12-17/old"
        assert row["folder"]=="2026-12-17/renamed"
        assert json.loads(row["evidence"])["date"][0]=="inferred"
        assert db.execute("SELECT count(*) FROM legacy_links").fetchone()[0]==1
        assert not list(query(db,candidate=True))


def test_one_operator_correction_does_not_propagate(tmp_path,history):
    for day,stamp in [("16","20261216_175452"),("17","20261217_153524")]:
        run=history/("2026-12-"+day)/stamp
        save(run/"run.json",dict(specimen="wse2-chip",bands=[dict(attempt="540nm-id",label="540nm",status="complete")]))
        (run/"operator.txt").write_text("540nm was actually 560nm")
        image(run/"540nm-id/light/frame.tif")
    with snapshot(tmp_path,history) as db:
        data=list(db.execute("SELECT * FROM datasets WHERE nominal_nm=540 ORDER BY date"))
        assert [r["physical_nm"] for r in data]==[560,None]
        assert json.loads(data[0]["evidence"])["physical_nm"][0]=="documented"


def test_no_overwrite_and_unsafe_references(tmp_path,history):
    target=tmp_path/"catalogue.sqlite"
    save(history/"stack.json",dict(frames=[dict(path="../private.tif")]))
    with snapshot(tmp_path,history) as db:
        assert db.execute("SELECT count(*) FROM issues").fetchone()[0]==1
    with pytest.raises(FileExistsError):
        build(target,locations=dict(history=history),repo=tmp_path/"checkout")
    with pytest.raises(ValueError):
        build(history/"index.db",locations=dict(history=history),repo=tmp_path/"checkout")
    assert not (history/"index.db").exists()


def test_gapped_apertures_and_calibration_guards(tmp_path,history):
    import hashlib

    settings=dict(aperture_mm=2.4,observation_mode=1,cassette_position=1)
    item=meta(80)
    for i, stop in enumerate([2.4,8.5,4.0]):
        folder=history/"2026-12-16"/str(i)
        image(folder/"a.tif")
        save(folder/"capture.json",dict(site="test",mounting_id="A" if i!=2 else "B",
             stage_mm=[1,1],stage_rotation_deg=0,stage_rotation_unit_code=2,
             optics=dict(settings,aperture_mm=stop),objective=20,illumination="broadband",
             frames=[dict(path="a.tif",metadata=item)]))
    profile=history/"flat"
    profile.mkdir()
    gain=profile/"gain.npy"
    gain.write_bytes(b"synthetic")
    save(profile/"profile.json",dict(gain_file=gain.name,objective=20,camera=dict(gain=999),
          sha256=hashlib.sha256(gain.read_bytes()).hexdigest(),independent_validation=True))
    with snapshot(tmp_path,history) as db:
        group=db.execute("SELECT * FROM sweeps").fetchone()
        assert group["stops"]==2
        assert group["mounting"]=="A"
        identity=next(iter(query(db,aperture=2.4)))["id"]
        match=next(flat_matches(db,identity))
        assert not match["compatible"]
        assert "different:gain" in match["blockers"]
        assert "missing_flat_optics" in match["blockers"]



def test_group_profile_only_belongs_to_numbered_frame(tmp_path,history):
    field=history/"2026-12-01"/"dither"
    image(field/"first.png")
    image(field/"second.png")
    save(field/"manifest.json",dict(sites=[dict(images=["first.png","second.png"],
         metadata=dict(meta(80),frame_number=22),frame_numbers=[22,23])],
         objective=20,pixel_to_stage_um=[[.2,0],[0,.2]]))
    with snapshot(tmp_path,history) as db:
        records=list(query(db,frames=True))
        assert [x["scene"] for x in records]==[80,None]
        assert records[0]["scene_scope"]=="partial"
        assert db.execute("SELECT count(*) FROM links WHERE role='stage_matrix'").fetchone()[0]==1
        assert json.loads(db.execute("SELECT pixel_um FROM datasets").fetchone()[0])==[[.2,0],[0,.2]]


def test_conflicting_image_headers_never_pass_a_linear_filter(tmp_path,history):
    image(history/"shot.png")
    for n,code in enumerate([80,16,80]):
        save(history/["frames.json","capture.json","series.json"][n],
             dict(frames=[dict(path="shot.png",metadata=meta(code))]))
    with snapshot(tmp_path,history) as db:
        assert not list(query(db,linear=True,frames=True))
        assert db.execute("SELECT count(*) FROM frames").fetchone()[0]==1
        assert db.execute("SELECT count(*) FROM issues").fetchone()[0]>=1


def test_missing_historical_entry_recovered_companion_and_removed_note(tmp_path,history):
    import csv
    import zipfile
    day=history/"2026-12-16"
    folder=day/"Studies"
    image(folder/"kept.png")
    source=folder/"copy-manifest.csv"
    with source.open("w",newline="") as out:
        writer=csv.writer(out)
        writer.writerow(["path","bytes"])
        writer.writerows([("Studies/kept.tif",10),("Studies/lost.tif",200),("Studies/review.txt",3)])
    packed=history/"_Browse/Removed records/2026-12-16.zip"
    packed.parent.mkdir(parents=True)
    with zipfile.ZipFile(packed,"w") as archive:
        archive.writestr("2026-12-16/Studies/review.txt","abc")
    with snapshot(tmp_path,history) as db:
        assert [r["status"] for r in db.execute("SELECT * FROM checks ORDER BY expected")]==[
            "companion","missing","retained_record"]
        assert db.execute("SELECT count(*) FROM frames").fetchone()[0]==1
        assert not (folder/"review.txt").exists()


def test_legacy_masks_and_layer_labels_are_not_truth(tmp_path,history):
    archive=tmp_path/"archive"
    image(archive/"Dataset/test/PDMS/prediction_mask/mono/x.png")
    save(history/"2026-12-15/annotated/manifest.json",
         dict(site="annotated-wse2",specimen="annotated-wse2",objective=20))
    with snapshot(tmp_path,history,archive=archive) as db:
        assert not list(query(db,annotated=True))
        old=next(iter(query(db,substrate="PDMS")))
        assert old["kind"]=="legacy_examples"
        assert db.execute("SELECT role FROM files WHERE root='archive'").fetchone()[0]=="annotation"
        field=db.execute("SELECT * FROM datasets WHERE root='history'").fetchone()
        evidence=json.loads(field["evidence"])
        assert evidence["material"][0]=="recorded"
        assert evidence["annotation"][0]=="inferred"
        assert field["na"] is None


def test_journal_measurements_win_over_unrelated_ancestor_settings(tmp_path,history):
    field=history/"2026-12-16/review"
    save(field/"capture.json",dict(configuration=dict(objective=50),initial_camera=meta(80)))
    save(field/"new"/"observation.json",dict(objective=20,substrate="glass",optics={"aperture_mm":1.2}))
    image(field/"new"/"unread.png")
    with snapshot(tmp_path,history) as db:
        record=db.execute("SELECT * FROM datasets WHERE folder LIKE '%/new'").fetchone()
        assert record["objective"]==20
        assert record["substrate"]=="glass"
        assert record["aperture_mm"]==1.2
        assert not list(query(db,linear=True))
        assert not list(query(db,material="x' OR 1=1 --"))



def test_filter_metadata_inherits_only_with_matching_attempt(tmp_path,history):
    run=history/"2026-12-17"/"field"
    save(run/"run.json",dict(status="complete",specimen="wse2-chip",objective_operator_confirmed=50,
         bands=[dict(label="540nm",attempt="540nm-failed",status="running"),
                dict(label="560nm",attempt="560nm-good",status="complete")]))
    for attempt in ("560nm-good","other"):
        save(run/attempt/"light"/"capture.json",dict(frames=[
            dict(file="light/a.tif",metadata=meta(80))]))
        image(run/attempt/"light"/"a.png")
    with snapshot(tmp_path,history) as db:
        data=list(db.execute("SELECT * FROM measurements ORDER BY folder"))
        assert len(data)==2
        assert data[0]["nominal_nm"]==560
        assert data[1]["nominal_nm"] is None
        assert data[0]["physical_nm"] is None
        assert data[0]["objective"]==50
        assert json.loads(data[0]["evidence"])["na"][0]=="unknown"


def test_repeated_settings_only_are_not_assigned_to_science_frames(tmp_path,history):
    folder=history/"2026-12-15"/"sweep"
    save(folder/"burst.json",dict(retained_every=3,saved=2,analyzed=6,
                                  moments="temporal-moments.npz",reference_metadata=meta(80)))
    rows=[]
    for i,scene in enumerate([16,80]):
        image(folder/f"{i}.png")
        rows.append(json.dumps(dict(path=f"{i}.png",metadata=meta(scene),index=i)))
    (folder/"frames.jsonl").write_text("\n".join(rows))
    with snapshot(tmp_path,history) as db:
        row=next(iter(query(db,linear=True,frames=True)))
        assert row["scene_scope"]=="mixed"
        assert row["path"].endswith("1.png")
        assert json.loads(db.execute("SELECT averaging FROM datasets").fetchone()[0])["saved"]==2
        assert db.execute("SELECT count(*) FROM frames").fetchone()[0]==2


def test_annotated_field_only_with_matching_evidence(tmp_path,history):
    site="verified-mono-unit"
    save(history/"evidence"/(site+"-rois.json"),dict(site=site,monolayer_xywh=[0,0,2,2]))
    for name,obj in [("sample",20),("transfer",50)]:
        save(history/name/"manifest.json",dict(site=site,specimen="wse2-chip",objective=obj))
        image(history/name/"shot.png")
    with snapshot(tmp_path,history) as db:
        labelled=list(query(db,annotated=True))
        assert len(labelled)==1 and labelled[0]["objective"]==20
        assert db.execute("SELECT count(*) FROM links WHERE role='operator_roi'").fetchone()[0]==1
        assert db.execute("SELECT count(*) FROM links WHERE role='reference_mask'").fetchone()[0]==0


def test_declared_calibration_needs_exact_profile_and_all_frames(tmp_path,history):
    import hashlib
    profile=dict(exposure_us=2000,gain=40,width=24,height=18,white_balance_rgb=[1,2,3],
                 processing={"scene":80},exposure_mode=2,mode=1,color=1,trigger_mode=0,
                 roi_left=1,roi_top=1,illumination="broadband")
    optics=dict(aperture_mm=2.4,observation_mode=1,cassette_position=1)
    for folder in ("complete","missing"):
        image(history/folder/"a.png")
        shots=[dict(path="a.png",metadata=dict(meta(80),recorded_camera_profile=profile))]
        if folder=="missing":
            shots.append(dict(path="b.png",metadata=shots[0]["metadata"]))
        save(history/folder/"capture.json",dict(objective=20,optics=optics,illumination="broadband",frames=shots))
    save(history/"flat/profile.json",dict(objective=20,independent_validation="fixture",
          optics=optics,camera=profile,band="broadband",policy="test only",
          gain_file="gain.npy",sha256=hashlib.sha256(b"known").hexdigest()))
    (history/"flat/gain.npy").write_bytes(b"known")
    with snapshot(tmp_path,history) as db:
        for folder in ("complete","missing"):
            identity=db.execute("SELECT id FROM datasets WHERE folder=?",(folder,)).fetchone()[0]
            assert next(flat_matches(db,identity))["compatible"]==(folder=="complete")


def test_export_cli_and_context_aliases(tmp_path,history,capsys):
    from flakefinder.datasets import write_snapshot
    import csv

    image(history/"2026-12-17"/"field"/"shot.png")
    save(history/"2026-12-17"/"field"/"capture.json",
         dict(objective=20,specimen="wse2-chip",frames=[dict(path="shot.png",metadata=meta(80))]))
    dest=tmp_path/"tables"
    with snapshot(tmp_path,history) as db:
        write_snapshot(db,dest)
        with pytest.raises(FileExistsError):
            write_snapshot(db,dest)
        with (dest/"campaigns.csv").open(newline="") as src:
            record=next(csv.DictReader(src))
            assert record["date"]=="2026-12-17" and record["linear_readbacks"]=="1"
        assert json.loads((dest/"summary.json").read_bytes())["linear_wse2_20x"]==1
        modes=list(db.execute("SELECT * FROM stored_images"))
        assert modes[0]["stored_width"]==24 and modes[0]["stored_height"]==18


def test_conflicting_parent_context_is_visible(tmp_path,history):
    save(history/"2026-12-04"/"manifest.json",dict(objective=10))
    save(history/"2026-12-04"/"child"/"observation.json",dict(objective=20))
    image(history/"2026-12-04"/"child"/"ref.png")
    with snapshot(tmp_path,history) as db:
        group=db.execute("SELECT * FROM datasets WHERE objective=20").fetchone()
        assert "check_context:objective" in json.loads(group["quality"])
        assert "observation.json" in json.loads(group["evidence"])["objective"][1]


def test_two_folders_with_an_unknown_pose_do_not_form_a_field(tmp_path,history):
    for aperture in [1.2,2.4]:
        folder=history/str(aperture)
        image(folder/"a.png")
        save(folder/"capture.json",dict(site="terrace",objective=20,aperture_mm=aperture,
             frames=[dict(path="a.png",metadata=meta(80))]))
    with snapshot(tmp_path,history) as db:
        assert not db.execute("SELECT * FROM sweeps").fetchall()
