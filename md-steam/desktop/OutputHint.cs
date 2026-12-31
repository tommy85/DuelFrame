using System;
using System.Drawing;
using System.Windows.Forms;

namespace DuelFrame
{
    internal sealed partial class Studio
    {
        // A control and its wrapper are one hover target, even when a duel
        // disables the control. Keep the explanation outside all three hit areas.
        readonly Timer hintDelay = new Timer { Interval = 350 };
        readonly Label outputHint = new Label {
            Visible = false, UseMnemonic = false, AccessibleRole = AccessibleRole.ToolTip,
            TextAlign = ContentAlignment.MiddleLeft, Padding = new Padding(16, 8, 16, 8)
        };
        Control hintTarget;

        void InstallOutputHint(Panel page)
        {
            Place(page, outputHint, 24, 8, 696, 94);
            outputHint.BackColor = Navy;
            outputHint.ForeColor = Color.White;
            outputHint.Font = Face(14);
            hintDelay.Tick += delegate { ShowOutputHint(Cursor.Position); };
            foreach (Control target in new Control[] { output[0], output[1], simulate })
            {
                foreach (Control source in new[] { target, target.Parent })
                {
                    source.MouseEnter += delegate { QueueOutputHint(target); };
                    source.MouseLeave += delegate { LeaveOutputHint(target, Cursor.Position); };
                    source.MouseDown += delegate { DismissOutputHint(); };
                }
            }
            Deactivate += delegate { DismissOutputHint(); };
            page.VisibleChanged += delegate { if (!page.Visible) DismissOutputHint(); };
            Disposed += delegate { hintDelay.Dispose(); };
        }

        void QueueOutputHint(Control target)
        {
            if (hintTarget == target || !target.Visible || pageIndex != 0) return;
            DismissOutputHint();
            hintTarget = target;
            hintDelay.Start();
        }

        bool OverOutputHintTarget(Point cursor)
        {
            if (hintTarget == null || !hintTarget.Visible || pageIndex != 0) return false;
            var area = hintTarget.Parent;
            return area != null && area.ClientRectangle.Contains(area.PointToClient(cursor));
        }

        void LeaveOutputHint(Control target, Point cursor)
        {
            if (hintTarget == target && !OverOutputHintTarget(cursor)) DismissOutputHint();
        }

        void ShowOutputHint(Point cursor)
        {
            hintDelay.Stop();
            if (!OverOutputHintTarget(cursor)) { DismissOutputHint(); return; }
            outputHint.Text = hintTarget.AccessibleDescription;
            outputHint.BringToFront();
            outputHint.Visible = true;
        }

        void DismissOutputHint()
        {
            hintDelay.Stop();
            hintTarget = null;
            outputHint.Visible = false;
        }

        protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
        {
            if (keyData == Keys.Escape && hintTarget != null)
            {
                DismissOutputHint();
                return true;
            }
            return base.ProcessCmdKey(ref msg, keyData);
        }
    }
}
