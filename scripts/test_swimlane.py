"""Run with python scripts/test_swimlane.py (requires a Chinese font)."""
import unittest
from swimlane import render_swimlane


def node(key,lane=0,top=100):
    return dict(id=key,lane=lane,top=top,type="task",text="确认")


def edge(a,b,**kwargs):
    return {"from":a,"to":b,**kwargs}


class LayoutTest(unittest.TestCase):
    def draw(self,nodes,arrows=(),**config):
        spec=dict(lanes=["甲","乙"],nodes=nodes,arrows=arrows,
                  config=dict(width=640,scale=2,**config))
        layout={}
        render_swimlane(spec,layout=layout)
        return layout

    def test_invalid_layouts(self):
        cases=[
            ("重叠",[node("a"),node("b",0,124)],{}),
            ("跨泳道",[node("a")],dict(node_w=340)),
            ("标题过大",[node("a")],dict(lane_size=48)),
            ("重复",[node("a"),node("a",1)],{}),
            ("字体",[node("a")],dict(font_candidates=[])),
        ]
        for msg,nodes,cfg in cases:
            with self.subTest(msg=msg),self.assertRaisesRegex(ValueError,msg):
                self.draw(nodes,**cfg)

    def test_outside(self):
        with self.assertRaisesRegex(ValueError,"越界"):
            self.draw([node("a"),node("b",1)],
                [edge("a","b",path=[[170,140],[170,550],[470,550],[470,140]])])

    def test_opposite(self):
        layout=self.draw([node("a"),node("b",1)],[edge("a","b"),edge("b","a")])
        self.assertEqual(len(layout["changes"]),1)
        self.assertFalse(layout["warnings"])
        self.assertGreater(len(layout["routes"][1]),2)

    def test_branch(self):
        path=[[170,140],[170,200],[470,200],[470,260]]
        nodes=[node("a"),node("b",0,260),node("c",1,260)]
        edges=[edge("a","b",note=["否"]),edge("a","c",path=path,sync="是")]
        layout=self.draw(nodes,edges)
        self.assertNotEqual(layout["routes"][0][0],layout["routes"][1][0])
        self.assertFalse(layout["warnings"])

    def test_locked_conflict(self):
        edges=[edge("a","b",path=[[270,120],[370,120]],lock_path=True),
               edge("b","a",path=[[370,120],[270,120]],lock_path=True)]
        with self.assertRaisesRegex(ValueError,"重叠"):
            self.draw([node("a"),node("b",1)],edges)


if __name__=="__main__":
    unittest.main()
