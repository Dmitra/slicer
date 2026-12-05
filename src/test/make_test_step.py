"""Synthetic stand-in: open tray with round holes through the walls plus a separate L hook."""
import sys
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt, gp_Ax2, gp_Dir
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
from OCP.TopoDS import TopoDS_Compound
from OCP.BRep import BRep_Builder


def box(x: float, y: float, z: float, dx: float, dy: float, dz: float) -> object:
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), dx, dy, dz).Shape()


def tray() -> object:
    shape = BRepAlgoAPI_Cut(box(-60, 0, 0, 120, 50, 30), box(-58, 2, 2, 116, 46, 30)).Shape()
    for i in range(7):
        for row in range(2):
            x = -48 + i * 16 + row * 8
            z = 9 + row * 11
            hole = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, -1, z), gp_Dir(0, 1, 0)), 4.0, 52).Shape()
            shape = BRepAlgoAPI_Cut(shape, hole).Shape()
    return shape


def hook() -> object:
    body = BRepAlgoAPI_Fuse(box(80, 0, 0, 5, 30, 4), box(80, 25, 0, 5, 5, 15)).Shape()
    fillet = BRepFilletAPI_MakeFillet(body)
    explorer = TopExp_Explorer(body, TopAbs_EDGE)
    count = 0
    while explorer.More() and count < 4:
        fillet.Add(0.8, TopoDS.Edge(explorer.Current()))
        explorer.Next()
        count += 1
    return fillet.Shape()


def main(path: str) -> None:
    compound = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(compound)
    builder.Add(compound, tray())
    builder.Add(compound, hook())
    writer = STEPControl_Writer()
    writer.Transfer(compound, STEPControl_AsIs)
    writer.Write(path)


if __name__ == "__main__":
    main(sys.argv[1])
