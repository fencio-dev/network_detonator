# Log eval-family calls in ruby programs in the room.
module RoomDyn
  def self.note(text)
    File.open("/tmp/room-dyn.log", "a") { |f| f.puts(text) }
  rescue StandardError
    nil
  end
end
module Kernel
  alias_method :room_orig_eval, :eval
  def eval(*args, &blk)
    ::RoomDyn.note("ruby eval")
    room_orig_eval(*args, &blk)
  end
end
class BasicObject
  alias_method :room_orig_instance_eval, :instance_eval
  def instance_eval(*args, &blk)
    ::RoomDyn.note("ruby instance_eval")
    room_orig_instance_eval(*args, &blk)
  end
end
