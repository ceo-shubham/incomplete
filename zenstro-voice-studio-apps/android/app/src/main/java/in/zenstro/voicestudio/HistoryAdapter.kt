package `in`.zenstro.voicestudio

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.button.MaterialButton

data class HistoryClip(
    val id: String,
    val label: String,
    val text: String,
    val meta: String,
    val wavPath: String? = null
)

class HistoryAdapter(
    private val onReplay: (HistoryClip) -> Unit,
    private val onLoadToStudio: (HistoryClip) -> Unit
) : RecyclerView.Adapter<HistoryAdapter.VH>() {

    private var items: List<HistoryClip> = emptyList()

    fun submitList(list: List<HistoryClip>) {
        items = list
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
        val v = LayoutInflater.from(parent.context).inflate(R.layout.item_history_clip, parent, false)
        return VH(v)
    }

    override fun getItemCount(): Int = items.size

    override fun onBindViewHolder(holder: VH, position: Int) {
        val item = items[position]
        holder.meta.text = item.meta
        holder.text.text = item.text
        holder.replayBtn.text = if (item.wavPath != null) "▶ Play WAV" else "▶ Replay"
        holder.replayBtn.setOnClickListener { onReplay(item) }
        holder.loadBtn.setOnClickListener { onLoadToStudio(item) }
    }

    class VH(view: View) : RecyclerView.ViewHolder(view) {
        val meta: TextView = view.findViewById(R.id.histMeta)
        val text: TextView = view.findViewById(R.id.histText)
        val replayBtn: MaterialButton = view.findViewById(R.id.histReplayBtn)
        val loadBtn: MaterialButton = view.findViewById(R.id.histLoadBtn)
    }
}
