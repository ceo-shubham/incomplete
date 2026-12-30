package `in`.zenstro.voicestudio

import android.graphics.Color
import android.view.ActionMode
import android.view.LayoutInflater
import android.view.Menu
import android.view.MenuItem
import android.view.View
import android.view.ViewGroup
import android.widget.CheckBox
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.button.MaterialButton

data class ScriptLine(
    val index: Int,
    val text: String,
    var selected: Boolean = false
)

class ScriptLineAdapter(
    private val onPlaySingle: (ScriptLine) -> Unit,
    private val onSpeakHighlight: (String) -> Unit,
    private val onSelectionCountChanged: (Int) -> Unit
) : RecyclerView.Adapter<ScriptLineAdapter.VH>() {

    private var items: MutableList<ScriptLine> = mutableListOf()
    private var activeIndex: Int? = null

    fun submitLines(newLines: List<ScriptLine>) {
        items = newLines.toMutableList()
        notifyDataSetChanged()
        onSelectionCountChanged(items.count { it.selected })
    }

    fun setActiveLine(index: Int?) {
        activeIndex = index
        notifyDataSetChanged()
    }

    fun getSelectedLines(): List<ScriptLine> = items.filter { it.selected }
    fun getAllLines(): List<ScriptLine> = items.toList()

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
        val v = LayoutInflater.from(parent.context).inflate(R.layout.item_script_line, parent, false)
        return VH(v)
    }

    override fun getItemCount(): Int = items.size

    override fun onBindViewHolder(holder: VH, position: Int) {
        val item = items[position]
        holder.lineNum.text = item.index.toString().padStart(2, '0')
        holder.lineText.text = item.text

        holder.lineCheck.setOnCheckedChangeListener(null)
        holder.lineCheck.isChecked = item.selected
        holder.lineCheck.setOnCheckedChangeListener { _, isChecked ->
            item.selected = isChecked
            onSelectionCountChanged(items.count { it.selected })
        }

        val isPlaying = activeIndex == item.index
        holder.itemView.setBackgroundColor(
            if (isPlaying) Color.parseColor("#EFF6FF") else Color.WHITE
        )

        holder.playBtn.setOnClickListener { onPlaySingle(item) }

        holder.lineText.customSelectionActionModeCallback = object : ActionMode.Callback {
            private val SPEAK_ID = 9001
            override fun onCreateActionMode(mode: ActionMode, menu: Menu): Boolean {
                menu.add(0, SPEAK_ID, 0, "▶ Speak Text")
                return true
            }
            override fun onPrepareActionMode(mode: ActionMode, menu: Menu): Boolean = false
            override fun onActionItemClicked(mode: ActionMode, menuItem: MenuItem): Boolean {
                if (menuItem.itemId == SPEAK_ID) {
                    val s = holder.lineText.selectionStart.coerceAtLeast(0)
                    val e = holder.lineText.selectionEnd.coerceAtLeast(0)
                    if (e > s) {
                        val sub = holder.lineText.text.substring(s, e).trim()
                        if (sub.isNotEmpty()) onSpeakHighlight(sub)
                    }
                    mode.finish()
                    return true
                }
                return false
            }
            override fun onDestroyActionMode(mode: ActionMode) {}
        }
    }

    class VH(view: View) : RecyclerView.ViewHolder(view) {
        val lineCheck: CheckBox = view.findViewById(R.id.lineCheck)
        val lineNum: TextView = view.findViewById(R.id.lineNum)
        val lineText: TextView = view.findViewById(R.id.lineText)
        val playBtn: MaterialButton = view.findViewById(R.id.playLineBtn)
    }
}
